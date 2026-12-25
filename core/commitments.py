from datetime import datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.models import (
    Commitment,
    CommitmentAdjustment,
    CommitmentPeriod,
    CommitmentRevision,
    Context,
    Projects,
    Sessions,
    SubProjects,
    Tag,
)
from core.utils import get_period_bounds


def commitment_applies_to_project(commitment: Commitment, project: Projects) -> bool:
    """
    Determine whether a commitment is relevant to a project based on aggregation
    scope and composable include/exclude rules.
    """
    if commitment.aggregation_type == "context":
        if commitment.context_id != project.context_id:
            return False
    elif commitment.aggregation_type == "tag":
        if not project.tags.filter(pk=commitment.tag_id).exists():
            return False
    elif commitment.aggregation_type == "project":
        if commitment.project_id != project.id:
            return False
    elif commitment.aggregation_type == "subproject":
        if not commitment.subproject_id:
            return False
        return commitment.subproject.parent_project_id == project.id
    else:
        return False

    include_tags = commitment.include_tags.all()
    exclude_tags = commitment.exclude_tags.all()
    include_projects = commitment.include_projects.all()
    exclude_projects = commitment.exclude_projects.all()
    include_subprojects = commitment.include_subprojects.all()

    if (
        include_tags.exists()
        and not project.tags.filter(pk__in=include_tags.values("pk")).exists()
    ):
        return False
    if (
        exclude_tags.exists()
        and project.tags.filter(pk__in=exclude_tags.values("pk")).exists()
    ):
        return False
    if include_projects.exists() and not include_projects.filter(pk=project.id).exists():
        return False
    if exclude_projects.exists() and exclude_projects.filter(pk=project.id).exists():
        return False
    if (
        include_subprojects.exists()
        and not include_subprojects.filter(parent_project=project).exists()
    ):
        return False

    return not lost_include_fields(commitment)


def commitment_applies_to_subproject(
    commitment: Commitment, subproject: SubProjects
) -> bool:
    project = subproject.parent_project

    if commitment.aggregation_type == "context":
        if commitment.context_id != project.context_id:
            return False
    elif commitment.aggregation_type == "tag":
        if not project.tags.filter(pk=commitment.tag_id).exists():
            return False
    elif commitment.aggregation_type == "project":
        if commitment.project_id != project.id:
            return False
    elif commitment.aggregation_type == "subproject":
        if commitment.subproject_id != subproject.id:
            return False
    else:
        return False

    include_tags = commitment.include_tags.all()
    exclude_tags = commitment.exclude_tags.all()
    include_projects = commitment.include_projects.all()
    exclude_projects = commitment.exclude_projects.all()
    include_subprojects = commitment.include_subprojects.all()
    exclude_subprojects = commitment.exclude_subprojects.all()

    if (
        include_tags.exists()
        and not project.tags.filter(pk__in=include_tags.values("pk")).exists()
    ):
        return False
    if (
        exclude_tags.exists()
        and project.tags.filter(pk__in=exclude_tags.values("pk")).exists()
    ):
        return False
    if include_projects.exists() and not include_projects.filter(pk=project.id).exists():
        return False
    if exclude_projects.exists() and exclude_projects.filter(pk=project.id).exists():
        return False
    if (
        include_subprojects.exists()
        and not include_subprojects.filter(pk=subproject.id).exists()
    ):
        return False
    if (
        exclude_subprojects.exists()
        and exclude_subprojects.filter(pk=subproject.id).exists()
    ):
        return False

    return not lost_include_fields(commitment)


def commitment_applies_to_context(commitment: Commitment, context_obj: Context) -> bool:
    if lost_include_fields(commitment):
        return False
    projects = Projects.objects.filter(user=commitment.user, context=context_obj)
    return any(commitment_applies_to_project(commitment, project) for project in projects)


def commitment_applies_to_tag(commitment: Commitment, tag_obj: Tag) -> bool:
    if lost_include_fields(commitment):
        return False
    projects = Projects.objects.filter(user=commitment.user, tags=tag_obj).distinct()
    return any(commitment_applies_to_project(commitment, project) for project in projects)


_SCOPE_LOOKUPS = {
    "context": "project__context_id",
    "tag": "project__tags",
    "project": "project_id",
    "subproject": "subprojects",
}
# The include/exclude rules that can narrow each kind of target.
_SCOPE_RULES = {
    "context": ("tag", "project", "subproject"),
    "tag": ("project", "subproject"),
    "project": ("subproject",),
    "subproject": (),
}


def _scope_sessions(user_id, aggregation_type, target_id, rule_ids, period_start, period_end):
    """Sessions ended in [start, end) that count toward a commitment's target.

    ``rule_ids`` returns the IDs held by an include/exclude field.
    """
    if target_id is None:
        return Sessions.objects.none()
    sessions = Sessions.objects.filter(
        user_id=user_id,
        end_time__isnull=False,
        end_time__gte=period_start,
        end_time__lt=period_end,
    ).filter(**{_SCOPE_LOOKUPS[aggregation_type]: target_id})
    for rule in _SCOPE_RULES[aggregation_type]:
        lookup = f"{_SCOPE_LOOKUPS[rule]}__in"
        include_ids = rule_ids(f"include_{rule}s")
        exclude_ids = rule_ids(f"exclude_{rule}s")
        if include_ids:
            sessions = sessions.filter(**{lookup: include_ids})
        if exclude_ids:
            sessions = sessions.exclude(**{lookup: exclude_ids})
    return sessions.distinct()


def get_commitment_sessions_queryset(commitment, period_start, period_end):
    revision = _active_revisions(commitment).last()
    if revision is not None:
        # A revision remembers deleted filter entries and the relations don't:
        # an include list that lost its last one must not count everything.
        return _revision_sessions_queryset(revision, period_start, period_end)
    return _scope_sessions(
        commitment.user_id,
        commitment.aggregation_type,
        getattr(commitment, f"{commitment.aggregation_type}_id"),
        lambda field: list(getattr(commitment, field).values_list("pk", flat=True)),
        period_start,
        period_end,
    )


FILTER_FIELDS = (
    "include_projects",
    "exclude_projects",
    "include_subprojects",
    "exclude_subprojects",
    "include_contexts",
    "exclude_contexts",
    "include_tags",
    "exclude_tags",
)


def snapshot_commitment_definition(commitment: Commitment) -> dict:
    """Return the immutable definition fields stored on a revision."""
    target = commitment.target_object
    filters = {}
    for field in FILTER_FIELDS:
        filters[field] = [
            {"id": obj.pk, "name": obj.name}
            for obj in getattr(commitment, field).all().order_by("pk")
        ]

    profile = getattr(commitment.user, "profile", None)
    timezone_name = getattr(profile, "timezone", None) or settings.TIME_ZONE
    return {
        "generation": commitment.generation,
        "aggregation_type": commitment.aggregation_type,
        "target_id": target.pk if target is not None else None,
        "target_name": target.name if target is not None else "",
        "filters_snapshot": filters,
        "commitment_type": commitment.commitment_type,
        "cadence": commitment.period,
        "target_value": commitment.target,
        "banking_enabled": commitment.banking_enabled,
        "max_balance": commitment.max_balance,
        "min_balance": commitment.min_balance,
        "start_date": commitment.start_date,
        "timezone": timezone_name,
    }


def _local_midnight(day, zone):
    return datetime.combine(day, datetime.min.time(), tzinfo=zone)


def _active_revisions(commitment):
    return commitment.revisions.filter(
        generation=commitment.generation,
        status=CommitmentRevision.STATUS_ACTIVE,
    ).order_by("effective_from_instant", "pk")


def _ensure_ledger_initialized(commitment: Commitment):
    """Anchor directly-created commitments at their start-date midnight.

    Service-created commitments already have an anchor and a revision. Initial
    credit, when present, is represented solely by an opening adjustment.
    """
    revision = _active_revisions(commitment).last()
    if commitment.ledger_start_at is not None and revision is not None:
        return revision

    definition = snapshot_commitment_definition(commitment)
    anchor = commitment.ledger_start_at or _local_midnight(
        definition["start_date"], ZoneInfo(definition["timezone"])
    )
    commitment.ledger_start_at = anchor
    commitment.needs_recompute = True
    commitment.save(update_fields=["ledger_start_at", "needs_recompute"])

    if revision is None:
        revision = CommitmentRevision.objects.create(
            commitment=commitment,
            effective_from_instant=anchor,
            status=CommitmentRevision.STATUS_ACTIVE,
            **definition,
        )
    return revision


def _snapshot_ids(revision, field):
    return [item["id"] for item in revision.filters_snapshot.get(field, [])]


def lost_include_fields(commitment, revision=None):
    """Include filters whose entries were all deleted, so nothing can match them.

    Only the revision still knows there was a limit. An exclude filter that
    empties has nothing left to exclude, so it isn't lost.
    """
    revision = revision or _active_revisions(commitment).last()
    if revision is None:
        return []
    fields = [f"include_{rule}s" for rule in _SCOPE_RULES[commitment.aggregation_type]]
    return [
        field
        for field in fields
        if _snapshot_ids(revision, field) and not getattr(commitment, field).exists()
    ]


def _revision_sessions_queryset(revision, period_start, period_end):
    return _scope_sessions(
        revision.commitment.user_id,
        revision.aggregation_type,
        revision.target_id,
        lambda field: _snapshot_ids(revision, field),
        period_start,
        period_end,
    )


def _revision_accrual(revision, period_start, period_end):
    sessions = list(
        _revision_sessions_queryset(revision, period_start, period_end)
        .order_by("pk")
        .values_list("pk", "start_time", "end_time")
    )
    total = sum((end - start for _, start, end in sessions), timedelta())
    # One numerator unit is 1/10000 minute.
    return total // timedelta(milliseconds=6), len(sessions)


def _revision_period_bounds(revision, reference_instant):
    """Get canonical cadence boundaries in a revision's frozen timezone."""
    with timezone.override(revision.timezone):
        return get_period_bounds(revision.cadence, reference_instant)


def _governing_revision(revisions, instant):
    """The last revision in effect at an instant, from an ordered list.

    A newly created or restarted ledger may begin partway through its first
    period; its first revision governs that period too.
    """
    governing = revisions[0]
    for revision in revisions:
        if revision.effective_from_instant <= instant:
            governing = revision
        else:
            break
    return governing


def _revision_actual(revision, period_start, period_end, reference_instant):
    """Evaluate a snapshot's completed sessions through an explicit instant."""
    accrual_end = min(period_end, reference_instant)
    if period_start >= accrual_end:
        return 0
    numerator, session_count = _revision_accrual(
        revision, period_start, accrual_end
    )
    if revision.commitment_type == "time":
        return numerator / 10000
    return session_count


def _balance_at(commitment, reference_instant):
    """Read the persisted ledger balance through ``reference_instant``.

    Use the same event ordering as :func:`recompute_commitment`. Closed rows
    already contain the canonical replay result; only adjustments after the
    latest closed row need to be applied here.
    """
    anchor = commitment.ledger_start_at
    if anchor is None:
        # Direct model creation starts at zero; nonzero openings are ledger
        # adjustments, never a second source of balance state.
        return 0

    rows = commitment.period_rows.filter(
        generation=commitment.generation,
        period_end__lte=reference_instant,
    ).order_by("-period_end", "-pk")
    latest_row = rows.first()
    running = latest_row.balance_out if latest_row is not None else 0
    latest_end = latest_row.period_end if latest_row is not None else anchor

    # Recompute orders adjustments before period-close events at equal
    # instants.  A row's balance_out therefore already includes adjustments at
    # its period_end, so only strictly later adjustments are applied.
    adjustment_filter = {
        "effective_at__gte" if latest_row is None else "effective_at__gt": latest_end,
        "effective_at__lte": reference_instant,
    }
    for adjustment in commitment.adjustments.filter(
        **adjustment_filter,
    ).order_by("effective_at", "seq"):
        if adjustment.kind in {
            CommitmentAdjustment.KIND_OPENING,
            CommitmentAdjustment.KIND_RESTART_CARRY,
        }:
            running = adjustment.amount
        else:
            running += adjustment.amount
    return running


def current_balance(commitment: Commitment) -> int:
    """Read the current ledger balance, reusing a replay on this instance."""
    if hasattr(commitment, "_current_balance"):
        return commitment._current_balance
    return _balance_at(commitment, timezone.now())


def get_commitment_evaluation(commitment, reference_instant=None) -> dict:
    """Evaluate the open commitment period at an explicit aware instant.

    The governing revision supplies cadence, target, type, timezone, and the
    immutable scope/filter snapshot.
    """
    if reference_instant is None:
        reference_instant = timezone.now()
    # Reconciliation is deliberately first: callers that subsequently inspect
    # period rows must never observe a stale derived ledger.
    reconcile_commitment(commitment)
    revision = _governing_revision(
        list(_active_revisions(commitment)), reference_instant
    )
    period_start, period_end = _revision_period_bounds(
        revision, reference_instant
    )
    effective_period_start = max(
        period_start,
        _local_midnight(revision.start_date, ZoneInfo(revision.timezone)),
        commitment.ledger_start_at,
    )
    actual = _revision_actual(
        revision,
        effective_period_start,
        period_end,
        reference_instant,
    )
    if revision.commitment_type == "time":
        actual = round(actual, 2)
    balance = _balance_at(commitment, reference_instant)
    target = revision.target_value
    percentage = min(round((actual / target) * 100, 1), 100) if target > 0 else 0
    if percentage >= 100:
        status = "complete"
    elif percentage >= 75:
        status = "approaching"
    elif percentage >= 50:
        status = "on-track"
    elif percentage >= 25:
        status = "warning"
    else:
        status = "behind"
    banked_credit = max(balance, 0) if revision.banking_enabled else 0
    covered_actual = actual + banked_credit
    return {
        "actual": actual,
        "target": target,
        "percentage": percentage,
        "balance": balance,
        "current_surplus": round(actual - target, 2),
        "status": status,
        "period_start": period_start,
        "effective_period_start": effective_period_start,
        "period_end": period_end,
        "commitment_type": revision.commitment_type,
        "period": revision.cadence,
        "timezone": revision.timezone,
        "enabled": revision.banking_enabled,
        "banked_credit": banked_credit,
        "covered_actual": covered_actual,
        "covered": covered_actual >= target,
        "remaining": max(target - covered_actual, 0),
        "revision": revision,
    }


def _periods_for_replay(revision, ledger_start_at, now):
    """The (start, accounted-from start, end) of each closed period, in UTC.

    Python never finds a local time in a clock change equal to its UTC instant,
    so local bounds would not match the saved rows.
    """
    ledger_start = max(
        ledger_start_at,
        _local_midnight(revision.start_date, ZoneInfo(revision.timezone)),
    )
    cursor = ledger_start
    periods = []
    while cursor <= now:
        period_start, period_end = _revision_period_bounds(revision, cursor)
        if period_end > now:
            break
        periods.append(
            tuple(
                instant.astimezone(dt_timezone.utc)
                for instant in (period_start, max(period_start, ledger_start), period_end)
            )
        )
        cursor = period_end + timedelta(seconds=1)
    return periods


def _activate_due_revision(commitment, now):
    pending = (
        commitment.revisions.filter(
            generation=commitment.generation,
            status=CommitmentRevision.STATUS_PENDING,
            effective_from_instant__lte=now,
        )
        .order_by("effective_from_instant", "pk")
        .first()
    )
    if pending is None:
        return False

    pending.status = CommitmentRevision.STATUS_ACTIVE
    pending.save(update_fields=["status"])
    commitment.target = pending.target_value
    commitment.banking_enabled = pending.banking_enabled
    commitment.max_balance = pending.max_balance
    commitment.min_balance = pending.min_balance
    commitment.save(
        update_fields=["target", "banking_enabled", "max_balance", "min_balance"]
    )
    for field in FILTER_FIELDS:
        relation = getattr(commitment, field)
        # Anything queued here may have been deleted while the edit waited.
        relation.set(relation.model.objects.filter(pk__in=_snapshot_ids(pending, field)))
    return True


def mutation_affects_ledger(commitment: Commitment, instant) -> bool:
    """Whether a mutation instant belongs to the current accounting ledger."""
    if commitment.ledger_start_at is None:
        return True
    return instant >= commitment.ledger_start_at


@transaction.atomic
def recompute_commitment(commitment: Commitment) -> None:
    """Rebuild current-generation derived periods and replay their event stream."""
    locked = Commitment.objects.select_for_update().get(pk=commitment.pk)
    now = timezone.now()
    _ensure_ledger_initialized(locked)

    if not locked.active:
        locked.needs_recompute = False
        locked.save(update_fields=["needs_recompute"])
        commitment._current_balance = _balance_at(locked, now)
        commitment.needs_recompute = False
        commitment.ledger_start_at = locked.ledger_start_at
        commitment.generation = locked.generation
        commitment.active = False
        return

    activated = _activate_due_revision(locked, now)
    revisions = list(_active_revisions(locked))
    anchor = locked.ledger_start_at
    desired = _periods_for_replay(revisions[0], anchor, now)
    existing = {
        row.period_start: row
        for row in locked.period_rows.filter(generation=locked.generation)
    }
    period_rows = []
    for period_start, effective_start, period_end in desired:
        revision = _governing_revision(revisions, period_start)
        accrued_numerator, session_count = _revision_accrual(
            revision, effective_start, period_end
        )
        row = existing.get(period_start)
        if row is None:
            row = CommitmentPeriod.objects.create(
                commitment=locked,
                generation=locked.generation,
                revision=revision,
                period_start=period_start,
                period_end=period_end,
                accrued_numerator=accrued_numerator,
                session_count=session_count,
                closed_at=now,
            )
        else:
            updates = {
                "revision": revision,
                "period_end": period_end,
                "accrued_numerator": accrued_numerator,
                "session_count": session_count,
            }
            changed_fields = [
                field for field, value in updates.items() if getattr(row, field) != value
            ]
            if changed_fields:
                for field, value in updates.items():
                    setattr(row, field, value)
                row.save(update_fields=changed_fields)
        period_rows.append(row)

    locked.period_rows.filter(generation=locked.generation).exclude(
        pk__in=[row.pk for row in period_rows]
    ).delete()

    events = []
    for adjustment in locked.adjustments.filter(
        effective_at__gte=anchor, effective_at__lte=now
    ):
        events.append((adjustment.effective_at, 0, adjustment.seq, adjustment))
    for row in period_rows:
        events.append((row.period_end, 1, row.period_start, row))
    events.sort(key=lambda event: (event[0], event[1], event[2]))

    running = 0
    for _, event_type, _, event in events:
        if event_type == 0:
            if event.kind in {
                CommitmentAdjustment.KIND_OPENING,
                CommitmentAdjustment.KIND_RESTART_CARRY,
            }:
                running = event.amount
            else:
                running += event.amount
            continue

        carryover_in = running
        revision = event.revision
        actual = (
            event.accrued_numerator / 10000
            if revision.commitment_type == "time"
            else event.session_count
        )
        surplus = actual - revision.target_value
        if revision.banking_enabled:
            running = int(
                max(
                    revision.min_balance,
                    min(revision.max_balance, running + surplus),
                )
            )
        row_updates = []
        if event.carryover_in != carryover_in:
            event.carryover_in = carryover_in
            row_updates.append("carryover_in")
        if event.balance_out != running:
            event.balance_out = running
            row_updates.append("balance_out")
        if row_updates:
            event.save(update_fields=row_updates)
    # Manual adjustments are effective immediately and remain unclamped until a
    # period-close event. ``running`` is therefore the authoritative post-replay
    # balance even when the final event is an adjustment.
    locked.needs_recompute = False
    locked.save(update_fields=["needs_recompute"])

    commitment._current_balance = running
    commitment.needs_recompute = False
    commitment.ledger_start_at = locked.ledger_start_at
    commitment.generation = locked.generation
    commitment.target = locked.target
    commitment.banking_enabled = locked.banking_enabled
    commitment.max_balance = locked.max_balance
    commitment.min_balance = locked.min_balance
    if activated:
        commitment._prefetched_objects_cache = {}


def get_commitment_progress(commitment, reference_instant=None) -> dict:
    """The evaluation fields the dashboard API returns as they are."""
    evaluation = get_commitment_evaluation(
        commitment, reference_instant=reference_instant
    )
    return {
        key: evaluation[key]
        for key in (
            "actual",
            "target",
            "percentage",
            "balance",
            "current_surplus",
            "status",
            "period_start",
            "effective_period_start",
            "period_end",
            "commitment_type",
            "period",
        )
    }


_ACTION_WINDOW = {
    "daily": timedelta(hours=6),
    "weekly": timedelta(days=2),
    "fortnightly": timedelta(days=2),
    "monthly": timedelta(days=3),
    "quarterly": timedelta(days=7),
    "yearly": timedelta(days=7),
}


def _action_window_start(evaluation):
    """Return the local-wall-time start of a cadence's final action window."""
    deadline = evaluation["period_end"]
    window = _ACTION_WINDOW[evaluation["period"]]
    if evaluation["period"] == "daily":
        # The daily contract is an elapsed six-hour window, which guarantees
        # an 18:00--23:59 local check slot remains inside it.
        return deadline - window
    zone = ZoneInfo(evaluation["timezone"])
    return _local_midnight(deadline.astimezone(zone).date() - window, zone)


def commitment_actionability(commitment, reference_instant) -> dict:
    """Return the sparse final-window action decision for a commitment.

    A commitment is actionable only while its open period is incomplete and
    the explicit instant lies inside the cadence's final action window.
    """
    evaluation = get_commitment_evaluation(commitment, reference_instant)
    deadline = evaluation["period_end"]
    return {
        "actionable": (
            not evaluation["covered"]
            and _action_window_start(evaluation) <= reference_instant < deadline
        ),
        "remaining": evaluation["remaining"],
        "deadline": deadline,
        "evaluation": evaluation,
    }


def calculate_commitment_streak(commitment) -> dict:
    """
    Calculate consecutive periods where commitment target was met, accounting
    for banked time/sessions that can cover deficits, and list the last 8.
    """
    now = timezone.now()
    start_dt = _local_midnight(
        commitment.start_date, timezone.get_current_timezone()
    )
    _, span_end = get_period_bounds(commitment.period, now)
    session_rows = list(
        get_commitment_sessions_queryset(commitment, start_dt, span_end)
        .order_by("end_time", "pk")
        .values_list("pk", "start_time", "end_time")
    )
    session_index = 0
    # Closed rows are authoritative where present. Periods from before the
    # ledger existed have none and are counted from the sessions.
    replay_rows = {
        row.period_start: row
        for row in commitment.period_rows.filter(
            generation=commitment.generation
        )
    }

    all_periods = []
    check_date = start_dt

    while True:
        period_start, period_end = get_period_bounds(commitment.period, check_date)
        is_current = period_start <= now < period_end

        bucket = []
        while (
            session_index < len(session_rows)
            and session_rows[session_index][2] < period_end
        ):
            bucket.append(session_rows[session_index])
            session_index += 1

        if commitment.commitment_type == "time":
            actual = sum(
                (end_time - start_time).total_seconds() / 60
                for _, start_time, end_time in bucket
            )
        else:
            actual = len(bucket)

        replay_row = replay_rows.get(period_start.astimezone(dt_timezone.utc))
        if replay_row is not None:
            actual = (
                replay_row.accrued_numerator / 10000
                if commitment.commitment_type == "time"
                else replay_row.session_count
            )

        all_periods.append(
            {
                "period_start": period_start,
                "effective_period_start": max(period_start, start_dt),
                "period_end": period_end,
                "actual": actual,
                "target": commitment.target,
                "is_current": is_current,
            }
        )

        if is_current or period_start > now:
            break

        check_date = period_end + timedelta(seconds=1)

    simulated_balance = 0
    for period in all_periods:
        surplus = period["actual"] - period["target"]

        if period["is_current"]:
            period["met"] = period["actual"] >= period["target"]
            period["saved_by_bank"] = False
        elif surplus >= 0:
            period["met"] = True
            period["saved_by_bank"] = False
            if commitment.banking_enabled:
                simulated_balance = min(
                    commitment.max_balance, simulated_balance + surplus
                )
        elif commitment.banking_enabled and simulated_balance + surplus >= 0:
            period["met"] = True
            period["saved_by_bank"] = True
            simulated_balance += surplus
        else:
            period["met"] = False
            period["saved_by_bank"] = False
            if commitment.banking_enabled:
                simulated_balance = max(
                    commitment.min_balance, simulated_balance + surplus
                )

    current_streak = 0
    for period in reversed(all_periods):
        if period["is_current"]:
            continue
        if period["met"]:
            current_streak += 1
        else:
            break

    return {"current_streak": current_streak, "periods": all_periods[-8:]}


def reconcile_commitment(commitment) -> None:
    """Recompute the ledger if it is dirty or a period closed since the last time."""
    commitment.__dict__.pop("_current_balance", None)
    state = Commitment.objects.only(
        "needs_recompute", "ledger_start_at", "generation"
    ).get(pk=commitment.pk)
    commitment.needs_recompute = state.needs_recompute
    commitment.ledger_start_at = state.ledger_start_at
    commitment.generation = state.generation
    if state.needs_recompute or state.ledger_start_at is None:
        return recompute_commitment(commitment)

    revision = _active_revisions(state).last()
    if revision is None:
        return recompute_commitment(commitment)

    # Only the last closed period matters, so start just before the open one.
    now = timezone.now()
    open_start = _revision_period_bounds(revision, now)[0].astimezone(dt_timezone.utc)
    closed_periods = _periods_for_replay(
        revision, max(state.ledger_start_at, open_start - timedelta(seconds=1)), now
    )
    if not closed_periods:
        return
    latest_start = (
        state.period_rows.filter(generation=state.generation)
        .order_by("-period_start")
        .values_list("period_start", flat=True)
        .first()
    )
    if latest_start != closed_periods[-1][0]:
        recompute_commitment(commitment)


def _period_row_is_met(row):
    """Apply one persisted period row's revision-specific banking rules."""
    revision = row.revision
    actual = (
        row.accrued_numerator / 10000
        if revision.commitment_type == "time"
        else row.session_count
    )
    available = actual
    if revision.banking_enabled:
        available += max(row.carryover_in, 0)
    return {
        "actual": actual,
        "target": revision.target_value,
        "balance": row.carryover_in,
        "banking_enabled": revision.banking_enabled,
        "met": available >= revision.target_value,
        "saved_by_bank": (
            revision.banking_enabled
            and available >= revision.target_value
            and actual < revision.target_value
        ),
        "period_start": row.period_start,
        "period_end": row.period_end,
    }


def weekly_commitment_score(user, window_start, window_end) -> dict:
    """Score active commitments whose canonical periods closed in a window.

    Session reporting uses ``[window_start, window_end)``.  Commitment periods
    are associated with the review by their exclusive ``period_end`` in
    ``(window_start, window_end]``: the period ending at the closing Monday
    midnight belongs to the preceding Monday--Sunday review.  The
    ``closed_at`` persistence timestamp may be later when reconciliation was
    lazy.  Each commitment contributes at most one result, regardless of how
    many daily periods closed in the window.
    """
    score = {"met_count": 0, "eligible_count": 0, "details": []}
    for commitment in Commitment.objects.filter(user=user, active=True).order_by("pk"):
        # Materializes periods closed since the last request.
        reconcile_commitment(commitment)
        rows = list(
            commitment.period_rows.filter(
                period_end__gt=window_start,
                period_end__lte=window_end,
            ).select_related("revision")
        )
        if not rows:
            continue
        period_results = [_period_row_is_met(row) for row in rows]
        met = all(result["met"] for result in period_results)
        score["eligible_count"] += 1
        if met:
            score["met_count"] += 1
        score["details"].append(
            {
                "commitment_id": commitment.pk,
                "period_count": len(period_results),
                "met_period_count": sum(
                    result["met"] for result in period_results
                ),
                "met": met,
                "periods": period_results,
            }
        )
    return score
