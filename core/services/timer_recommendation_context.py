"""Account-scoped rich context assembly for timer Luna recommendations."""

import copy
import hashlib
import json
from datetime import datetime, timedelta

from django.db.models import F, Prefetch, Subquery, Window
from django.db.models.functions import RowNumber
from django.utils import timezone

from core.commitments import _SCOPE_RULES, _snapshot_ids, get_commitment_evaluation
from core.models import Commitment, Projects, Sessions, SubProjects
from core.utils import filter_by_context

from .recommendation_state import MAX_CANDIDATES, MAX_ID_LENGTH


def _iso(value):
    return timezone.localtime(value).isoformat()


def _duration_minutes(session):
    return round(max((session.end_time - session.start_time).total_seconds(), 0) / 60, 2)


def _safe_subprojects(session):
    return [
        sub
        for sub in session.subprojects.all()
        if sub.user_id == session.user_id and sub.parent_project_id == session.project_id
    ]


def _session_row(session):
    return {
        "id": session.id,
        "project_id": session.project_id,
        "subproject_ids": [sub.id for sub in _safe_subprojects(session)],
        "started_at": _iso(session.start_time),
        "ended_at": _iso(session.end_time),
        "duration_minutes": _duration_minutes(session),
        "note": session.note or "",
    }


def _timer_row(session, now):
    subs = _safe_subprojects(session)
    elapsed = max((now - session.start_time).total_seconds(), 0)
    return {
        "id": session.id,
        "project_id": session.project_id,
        "project_name": session.project.name,
        "subproject_ids": [sub.id for sub in subs],
        "subproject_names": [sub.name for sub in subs],
        "started_at": _iso(session.start_time),
        "elapsed_minutes": round(elapsed / 60, 2),
        "note": session.note or "",
    }


def revision_matches_candidate(revision, project, subproject_ids):
    """Mirror ``_revision_sessions_queryset`` for candidate eligibility."""
    actual = {
        "context": {project.context_id},
        "tag": {tag.id for tag in project.tags.all()},
        "project": {project.id},
        "subproject": set(subproject_ids),
    }
    if revision.target_id not in actual[revision.aggregation_type]:
        return False
    for rule in _SCOPE_RULES[revision.aggregation_type]:
        includes = _snapshot_ids(revision, f"include_{rule}s")
        excludes = _snapshot_ids(revision, f"exclude_{rule}s")
        if includes and actual[rule].isdisjoint(includes):
            return False
        if not actual[rule].isdisjoint(excludes):
            return False
    return True


def _ytd_totals(user, project_ids, now):
    local_now = timezone.localtime(now)
    year_start = timezone.make_aware(
        datetime.combine(local_now.date().replace(month=1, day=1), datetime.min.time()),
        local_now.tzinfo,
    )
    sessions = (
        Sessions.objects.filter(
            user=user,
            project__user=user,
            project_id__in=project_ids,
            end_time__isnull=False,
            end_time__gte=year_start,
            end_time__lt=now,
        )
        .only("id", "project_id", "start_time", "end_time")
        .order_by("end_time", "id")
    )
    totals = {}
    for session in sessions:
        month = timezone.localtime(session.end_time).strftime("%Y-%m")
        item = totals.setdefault(session.project_id, {}).setdefault(
            month, {"session_count": 0, "duration_minutes": 0}
        )
        item["session_count"] += 1
        # An int 0 for zero-length sessions: 0.0 would change the cache key.
        item["duration_minutes"] += _duration_minutes(session) or 0
    return {
        project_id: [{"month": month, **values} for month, values in sorted(months.items())]
        for project_id, months in totals.items()
    }


def _project_row(project, ytd):
    return {
        "id": project.id,
        "name": project.name,
        "description": project.description or "",
        "status": project.status,
        "context": (
            {
                "id": project.context_id,
                "name": project.context.name,
                "description": project.context.description,
            }
            if project.context
            else None
        ),
        "tags": [{"id": tag.id, "name": tag.name} for tag in project.tags.all()],
        "subprojects": [
            {"id": sub.id, "name": sub.name, "description": sub.description or ""}
            for sub in project.subprojects.all()
            if sub.user_id == project.user_id
        ],
        "ytd_monthly_totals": ytd.get(project.id, []),
    }


def _commitment_row(commitment, evaluation, candidates, projects_by_id, now):
    revision = evaluation["revision"]
    eligible = []
    for candidate in candidates:
        project = projects_by_id.get(candidate["project_id"])
        if project and revision_matches_candidate(
            revision, project, candidate["subproject_ids"]
        ):
            eligible.append(candidate["id"])
    remaining_seconds = max((evaluation["period_end"] - now).total_seconds(), 0)
    return {
        "id": commitment.id,
        "name": commitment.target_name,
        "aggregation_type": revision.aggregation_type,
        "target_name": revision.target_name,
        "commitment_type": evaluation["commitment_type"],
        "period": evaluation["period"],
        "target": evaluation["target"],
        "actual": evaluation["actual"],
        "percentage": evaluation["percentage"],
        "status": evaluation["status"],
        "period_start": _iso(evaluation["period_start"]),
        "effective_period_start": _iso(evaluation["effective_period_start"]),
        "period_end": _iso(evaluation["period_end"]),
        "timezone": evaluation["timezone"],
        "time_remaining_seconds": round(remaining_seconds, 2),
        "time_remaining_minutes": round(remaining_seconds / 60, 2),
        "banking": {
            "enabled": evaluation["enabled"],
            "balance": evaluation["balance"],
            "banked_credit": evaluation["banked_credit"],
            "covered_actual": evaluation["covered_actual"],
            "covered": evaluation["covered"],
            "remaining": evaluation["remaining"],
        },
        "eligible_candidate_ids": eligible,
        "canonical_revision": {
            "generation": revision.generation,
            "effective_from": _iso(revision.effective_from_instant),
            "aggregation_type": revision.aggregation_type,
            "target_id": revision.target_id,
            "filters_snapshot": revision.filters_snapshot,
        },
    }


def build_recommendation_candidates(user, selected_context):
    """Return active, selected-context candidates excluding all running projects."""
    from core.services.timer_suggestions import (
        build_timer_suggestions,
        recommendation_candidate_id,
    )

    active_projects = {
        project.id: project
        for project in filter_by_context(
            Projects.objects.filter(user=user, status="active")
            .select_related("context")
            .prefetch_related("tags", "subprojects"),
            selected_context,
        )
    }
    running_projects = set(
        Sessions.objects.filter(user=user, project__user=user, end_time__isnull=True)
        .values_list("project_id", flat=True)
    )
    by_id = {}

    def add_combo(project, subs, *, signal, reason=""):
        if project.id in running_projects:
            return
        candidate_id = recommendation_candidate_id(project, subs)
        if len(candidate_id) > MAX_ID_LENGTH:
            return  # The project itself is still offered below.
        if candidate_id in by_id:
            signals = by_id[candidate_id]["signals"]
            if signal not in signals:
                signals.append(signal)
            return
        by_id[candidate_id] = {
            "id": candidate_id,
            "project_id": project.id,
            "project_name": project.name,
            "subproject_ids": [sub.id for sub in subs],
            "subprojects": [{"id": sub.id, "name": sub.name} for sub in subs],
            "context_reason": reason,
            "reason": reason,
            "signals": [signal],
        }

    suggestions = build_timer_suggestions(user, selected_context)
    for group_name in ("commitments", "habits", "recent"):
        for suggestion in suggestions[group_name]:
            project = suggestion["project"]
            if project.id not in active_projects:
                continue
            subs = [
                sub
                for sub in suggestion["subprojects"]
                if sub.user_id == user.id and sub.parent_project_id == project.id
            ]
            # The UI habit label contains HH:MM; use its stable evidence text.
            # The model already receives the actual current time separately.
            detail = suggestion["recommendation_detail"]
            add_combo(
                project,
                subs,
                signal={
                    "kind": suggestion["kind"],
                    "detail": detail,
                    "metric": suggestion["metric"],
                },
                reason=detail,
            )

    # Deterministic sections are intentionally small for the ordinary timer
    # page. Luna's candidate pool also considers every recent combo so a useful
    # subproject is not lost merely because it fell outside those UI limits.
    now = timezone.now()
    for session in (
        filter_by_context(
            Sessions.objects.filter(
                user=user,
                project__user=user,
                end_time__isnull=False,
                end_time__gte=now - timedelta(days=30),
                end_time__lt=now,
            )
            .only("id", "user_id", "project_id")
            .prefetch_related(Prefetch(
                "subprojects",
                queryset=SubProjects.objects.only(
                    "id", "name", "user_id", "parent_project_id"
                ),
            ))
            .order_by("-end_time", "-id"),
            selected_context,
        )
    ):
        project = active_projects.get(session.project_id)
        if project is None:
            continue
        add_combo(
            project,
            _safe_subprojects(session),
            signal={"kind": "history", "detail": "Completed in the last 30 days", "metric": None},
        )

    # A fulfilled commitment is still useful context, and a subproject-only
    # commitment must remain eligible even if it has no recent session.
    commitments = Commitment.objects.filter(user=user, active=True).select_related(
        "project", "subproject", "context", "tag"
    )
    for commitment in commitments:
        revision = get_commitment_evaluation(commitment)["revision"]
        for project in active_projects.values():
            own_subs = [sub for sub in project.subprojects.all() if sub.user_id == user.id]
            for subs in [[], *([sub] for sub in own_subs)]:
                if revision_matches_candidate(revision, project, [sub.id for sub in subs]):
                    add_combo(
                        project,
                        subs,
                        signal={
                            "kind": "commitment",
                            "detail": "Eligible for a tracked commitment",
                            "metric": None,
                        },
                    )

    for project in active_projects.values():
        if recommendation_candidate_id(project, []) not in by_id:
            add_combo(
                project,
                [],
                signal={"kind": "active", "detail": "Active project", "metric": None},
            )
    return list(by_id.values())


def build_recommendation_context(user, selected_context, candidates):
    """Build the account-wide rich state used to score selected-context candidates."""
    now = timezone.now()
    local_now = timezone.localtime(now)
    recent_start = now - timedelta(days=30)
    recent = list(
        Sessions.objects.filter(
            user=user,
            project__user=user,
            end_time__isnull=False,
            end_time__gte=recent_start,
            end_time__lte=now,
        )
        .prefetch_related("subprojects")
        .order_by("-end_time", "-id")
    )
    recent_duration_minutes = round(sum(_duration_minutes(session) or 0 for session in recent), 2)
    candidate_project_ids = {candidate["project_id"] for candidate in candidates}
    recent_project_ids = {session.project_id for session in recent}
    missing = candidate_project_ids - recent_project_ids
    older = []
    if missing:
        # Rank only narrow columns in SQL. Pull full notes and relationships
        # for one latest older session per missing project, not every older
        # session in the account before discarding all but one in Python.
        latest_older_ids = (
            Sessions.objects.filter(
                user=user,
                project__user=user,
                project_id__in=missing,
                end_time__isnull=False,
                end_time__lt=recent_start,
            )
            .order_by()
            .annotate(_project_rank=Window(
                expression=RowNumber(),
                partition_by=[F("project_id")],
                order_by=[F("end_time").desc(), F("id").desc()],
            ))
            .filter(_project_rank=1)
            .values("id")
        )
        older = list(
            Sessions.objects.filter(pk__in=Subquery(latest_older_ids))
            .prefetch_related("subprojects")
            .order_by("-end_time", "-id")
        )

    running = list(
        Sessions.objects.filter(user=user, project__user=user, end_time__isnull=True)
        .select_related("project")
        .prefetch_related("subprojects")
        .order_by("start_time", "id")
    )
    commitments = []
    target_ids = set()
    for commitment in Commitment.objects.filter(user=user, active=True).select_related(
        "project", "subproject", "context", "tag"
    ).order_by("id"):
        evaluation = get_commitment_evaluation(commitment, now)
        commitments.append((commitment, evaluation))
        if commitment.project_id:
            target_ids.add(commitment.project_id)
        if commitment.subproject_id:
            target_ids.add(commitment.subproject.parent_project_id)

    running_project_ids = {timer.project_id for timer in running}
    all_project_ids = candidate_project_ids | recent_project_ids | running_project_ids | {
        session.project_id for session in older
    } | target_ids
    project_rows = list(
        Projects.objects.filter(user=user, id__in=all_project_ids)
        .select_related("context")
        .prefetch_related("tags", "subprojects")
        .order_by("id")
    )
    projects_by_id = {project.id: project for project in project_rows}
    ytd = _ytd_totals(user, all_project_ids, now)
    commitment_rows = [
        _commitment_row(commitment, evaluation, candidates, projects_by_id, now)
        for commitment, evaluation in commitments
    ]
    links = {candidate["id"]: [] for candidate in candidates}
    for row in commitment_rows:
        for candidate_id in row["eligible_candidate_ids"]:
            links[candidate_id].append(row["id"])
    for candidate in candidates:
        candidate["commitment_ids"] = links[candidate["id"]]

    coverage = {
        "candidate_count_before_cap": len(candidates) + 1,
        "active_context_only": True,
        "running_projects_excluded": sorted(running_project_ids),
    }
    activity_limit = MAX_CANDIDATES - 1  # Reserve one place for starting nothing.
    omitted_count = max(len(candidates) - activity_limit, 0)
    if omitted_count:
        candidates.sort(
            key=lambda candidate: (not candidate["commitment_ids"], candidate["id"])
        )
        coverage["omitted_candidate_ids"] = [
            candidate["id"] for candidate in candidates[activity_limit:]
        ][:100]
        candidates[:] = candidates[:activity_limit]
    candidates.append({
        "id": "no_activity",
        "project_id": None,
        "project_name": "Start nothing for now",
        "subproject_ids": [],
        "subprojects": [],
        "reason": "Do not start a new tracked activity now. This can mean taking a break, leaving time unstructured, or continuing an already-running activity. It does not stop any timer. Evaluate this as a valid option using the same evidence and rubric; do not assume fatigue or free time when unknown.",
        "commitment_ids": [],
        "signals": [],
    })
    sent_ids = {candidate["id"] for candidate in candidates}
    for row in commitment_rows:
        row["eligible_candidate_ids"] = [
            candidate_id
            for candidate_id in row["eligible_candidate_ids"]
            if candidate_id in sent_ids
        ]
    coverage["candidate_count_sent"] = len(candidates)
    coverage["omitted_candidate_count"] = omitted_count

    return {
        "now": {
            "local_datetime": local_now.isoformat(),
            "local_date": local_now.date().isoformat(),
            "local_time": local_now.strftime("%H:%M:%S"),
            "weekday": local_now.strftime("%A"),
            "timezone": str(local_now.tzinfo),
        },
        "active_context": {
            "id": selected_context.id if selected_context else None,
            "name": selected_context.name if selected_context else "all",
            "mode": "single" if selected_context else "all",
        },
        "history_coverage": {
            "requested_days": 30,
            "from_inclusive": _iso(recent_start),
            "to_exclusive": _iso(now),
            "query_complete": True,
            "notes_truncated": False,
            "recent_completed_sessions_before_budget": len(recent),
            "older_latest_sessions_before_budget": len(older),
            "recent_duration_minutes": recent_duration_minutes,
        },
        "projects": [_project_row(project, ytd) for project in project_rows],
        "commitments": commitment_rows,
        "recent_completed_sessions": [_session_row(session) for session in recent],
        "older_latest_sessions": [_session_row(session) for session in older],
        "running_timers": [_timer_row(timer, now) for timer in running],
        "candidate_coverage": coverage,
    }


def recommendation_cache_key(user, candidates, context):
    """Fingerprint evidence; the persistent cache controls the 30-minute age.

    Exact clock, sliding query boundaries and elapsed counters must not turn
    every page load into a fresh provider call. Local date is still included.
    """
    cache_context = copy.deepcopy(context)
    del cache_context["now"]["local_datetime"], cache_context["now"]["local_time"]
    history = cache_context["history_coverage"]
    del history["from_inclusive"], history["to_exclusive"]
    for timer in cache_context["running_timers"]:
        del timer["elapsed_minutes"]
    for commitment in cache_context["commitments"]:
        del commitment["time_remaining_seconds"], commitment["time_remaining_minutes"]
    digest = hashlib.sha256(
        json.dumps(
            {"candidates": candidates, "context": cache_context},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
    ).hexdigest()
    selected = context["active_context"]
    return f"luna-timers:v3:{user.id}:{selected['mode']}:{selected['id'] or 'all'}:{digest}"
