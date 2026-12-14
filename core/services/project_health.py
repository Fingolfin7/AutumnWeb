"""Where a project's plan stands: deadlines, time budgets and metric pace.

One place for the arithmetic shared by Home's project health, the weekly
review's metric progress and the weekly email, so they never disagree.

Readings are ``(recorded_at, value)`` pairs. A "total" metric adds its
readings up (pages read), a "latest" one is its newest reading (a weight). A
target below the start counts down.
"""

from datetime import timedelta

from django.db.models import Prefetch

from core.models import ProjectReading, Projects
from core.totals import annotate_project_totals

DUE_WITHIN_DAYS = 14  # Also keeps a project off the quiet list (projects/logic.ts).
PACE_DAYS = 28
BASELINE_WEEKS = 4


def metric_now(kind, readings):
    """The metric's current value from readings newest first, or None."""
    if not readings:
        return None
    if kind == "total":
        return sum(value for _, value in readings)
    return readings[0][1]


def metric_value_at(kind, readings, instant):
    """The metric as it stood just before ``instant`` (None with no reading yet)."""
    return metric_now(kind, [(when, value) for when, value in readings if when < instant])


def metric_baseline(project, readings):
    """Where progress is measured from: zero for a total, else the start value or
    the first reading."""
    if project.metric_kind == "total":
        return 0.0
    if project.metric_start is not None:
        return project.metric_start
    return readings[-1][1] if readings else None


def counts_down(project, readings):
    base = metric_baseline(project, readings)
    return project.metric_target is not None and base is not None and project.metric_target < base


def remaining_to_target(project, readings, current):
    """How far is left to the target (negative once past it), or None."""
    if project.metric_target is None or current is None:
        return None
    if counts_down(project, readings):
        return current - project.metric_target
    return project.metric_target - current


def recent_rate(project, readings, current, now, days=PACE_DAYS):
    """Movement per day over the last ``days`` (signed, in the metric's units),
    or None without enough readings to tell."""
    since = now - timedelta(days=days)
    recent = [(when, value) for when, value in readings if when >= since]
    if project.metric_kind == "total":
        return sum(value for _, value in recent) / days if recent else None
    older = [value for when, value in readings if when < since]
    if not older and len(recent) < 2:
        return None
    return (current - (older[0] if older else recent[-1][1])) / days


def projected_at(project, readings, current, now, days_left):
    """Where the recent rate lands after ``days_left`` days, or None."""
    if days_left <= 0 or current is None:
        return None
    rate = recent_rate(project, readings, current, now)
    if not rate:
        return None
    return current + rate * days_left


def falling_behind(project, readings, current, now, days_left):
    """True when the target isn't reached and the recent pace won't reach it
    by the due date (no movement at all counts as behind)."""
    left = remaining_to_target(project, readings, current)
    if left is None or left <= 0 or days_left is None or days_left <= 0:
        return False
    projected = projected_at(project, readings, current, now, days_left)
    if projected is None:
        return True
    return remaining_to_target(project, readings, projected) > 0


def due_words(days):
    if days == 0:
        return "due today"
    if days == 1:
        return "due tomorrow"
    if days > 0:
        return f"due in {days} days"
    return f"{-days} day{'s' if days != -1 else ''} late"


def number(value):
    return f"{round(value, 2):g}"


def with_unit(value, unit):
    if not unit:
        return number(value)
    return f"{number(value)}{unit}" if unit[0] in "%°" else f"{number(value)} {unit}"


def _duration(minutes):
    total = max(0, int(round(minutes)))
    hours, minutes = divmod(total, 60)
    if hours and minutes:
        return f"{hours}h {minutes}m"
    return f"{hours}h" if hours else f"{minutes}m"


def _readings_prefetch():
    return Prefetch(
        "readings",
        queryset=ProjectReading.objects.order_by("-recorded_at", "-id"),
        to_attr="health_readings",
    )


def _pairs(project):
    return [(reading.recorded_at, reading.value) for reading in project.health_readings]


def project_health(projects, *, today, now):
    """Active projects that need a look, most urgent first.

    ``projects`` is a queryset already narrowed to the account (and context).
    Each row: project, severity (late, soon or watch) and the reasons, in words.
    """
    rows = []
    queryset = annotate_project_totals(
        projects.filter(status="active").select_related("context")
    ).prefetch_related(_readings_prefetch())
    for project in queryset:
        reasons, severity = [], None
        days_left = (project.due_date - today).days if project.due_date else None
        if days_left is not None and days_left <= DUE_WITHIN_DAYS:
            reasons.append(due_words(days_left))
            severity = "late" if days_left < 0 else "soon"
        if project.estimate_minutes:
            spent = project.derived_total_time
            if spent >= project.estimate_minutes:
                over = spent - project.estimate_minutes
                reasons.append(
                    f"time budget used up ({_duration(over)} over)" if over >= 1 else "time budget used up"
                )
                severity = "late"
        if project.metric_name and project.metric_target is not None:
            readings = _pairs(project)
            current = metric_now(project.metric_kind, readings)
            if falling_behind(project, readings, current, now, days_left):
                projected = projected_at(project, readings, current, now, days_left)
                target = with_unit(project.metric_target, project.metric_unit)
                reasons.append(
                    f"{project.metric_name} behind, about {with_unit(projected, project.metric_unit)} "
                    f"of {target} by the due date at this pace"
                    if projected is not None
                    else f"{project.metric_name} hasn't moved toward {target} lately"
                )
                severity = severity or "watch"
        if reasons:
            rows.append(
                {
                    "project": {"id": project.pk, "name": project.name},
                    "context": project.context.name if project.context_id else None,
                    "due_date": project.due_date,
                    "severity": severity,
                    "reasons": reasons,
                }
            )
    order = {"late": 0, "soon": 1, "watch": 2}
    rows.sort(key=lambda row: (order[row["severity"]], row["due_date"] or today + timedelta(days=36500), row["project"]["name"].casefold()))
    return rows


def _window_change(kind, readings, start, end):
    """How much the metric moved inside [start, end)."""
    if kind == "total":
        return sum(value for when, value in readings if start <= when < end)
    before = metric_value_at(kind, readings, start)
    after = metric_value_at(kind, readings, end)
    if after is None:
        return None
    if before is None:
        inside = [value for when, value in readings if start <= when < end]
        before = inside[-1] if inside else None  # oldest reading in the window
    return None if before is None else after - before


def weekly_metric_progress(user, start, end, zone, *, weeks=BASELINE_WEEKS):
    """Each tracked number's movement in the reviewed week [start, end), against
    the previous ``weeks`` weeks and what the target needs, with time alongside.

    ``start`` and ``end`` are the review window's instants (local midnights in
    the account's zone), so readings land in the week the user saw them in.
    """
    projects = (
        Projects.objects.filter(user=user, status__in=("active", "paused"))
        .exclude(metric_name="")
        .prefetch_related(_readings_prefetch())
        .order_by("name")
    )
    rows = []
    for project in projects:
        readings = _pairs(project)
        week_change = _window_change(project.metric_kind, readings, start, end)
        earlier = [
            _window_change(project.metric_kind, readings, start - timedelta(weeks=n + 1), start - timedelta(weeks=n))
            for n in range(weeks)
        ]
        earlier_known = [value for value in earlier if value is not None]
        readings_in_week = sum(1 for when, _ in readings if start <= when < end)
        if not readings_in_week and not earlier_known and week_change is None:
            continue
        current = metric_value_at(project.metric_kind, readings, end)
        minutes = _minutes(project, start, end)
        usual_minutes = _minutes(project, start - timedelta(weeks=weeks), start) / weeks
        needed = None
        left = remaining_to_target(project, readings, current)
        if left is not None and left > 0 and project.due_date:
            week_end_date = (end.astimezone(zone) - timedelta(seconds=1)).date()
            weeks_left = (project.due_date - week_end_date).days / 7
            if weeks_left > 0:
                needed = left / weeks_left
        direction = -1 if counts_down(project, readings) else 1
        rows.append(
            {
                "project": {"id": project.pk, "name": project.name},
                "metric": project.metric_name,
                "unit": project.metric_unit,
                "kind": project.metric_kind,
                "current": current,
                "target": project.metric_target,
                "week_change": week_change,
                "usual_change": sum(earlier_known) / len(earlier_known) if earlier_known else None,
                "previous_changes": earlier,
                "readings_in_week": readings_in_week,
                # Toward the target is positive whichever way the target lies.
                "toward_target": None if week_change is None or project.metric_target is None else week_change * direction,
                "remaining": left,
                "needed_per_week": needed,
                "minutes": round(minutes, 2),
                "usual_minutes": round(usual_minutes, 2),
            }
        )
    return rows


def _minutes(project, start, end):
    return sum(
        (ended - started).total_seconds() / 60
        for started, ended in project.sessions.filter(
            end_time__isnull=False, end_time__gte=start, end_time__lt=end
        ).values_list("start_time", "end_time")
    )
