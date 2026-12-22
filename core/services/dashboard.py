from datetime import datetime, time, timedelta

from django.db.models import Min, Prefetch, Q
from django.utils import timezone

from core.commitments import (
    calculate_commitment_streak,
    get_commitment_progress,
    reconcile_commitment,
)
from core.models import Commitment, Projects, Sessions, SubProjects
from core.services.project_health import project_health
from core.timeline import DEFAULT_RANGE, build_timeline
from core.totals import session_minute_totals_since
from core.utils import (
    calculate_daily_activity_streak,
    filter_by_active_context,
    group_sessions_by_date,
    stop_expired_timers,
)


QUICK_START_LIMIT = 3
QUICK_START_LOOKBACK = 40

RECENT_SESSION_DAY_LIMIT = 3
RECENT_SESSION_EXPANSION_THRESHOLD = 3
RECENT_SESSION_EXPANSION_LIMIT = 5


def _combo_key(session):
    return (session.project_id, frozenset(sub.id for sub in session.subprojects.all()))


def build_quick_starts(recent_sessions, active_timers):
    running = {_combo_key(timer) for timer in active_timers}
    seen = set()
    quick_starts = []
    for session in recent_sessions:
        key = _combo_key(session)
        if key in running or key in seen:
            continue
        seen.add(key)
        quick_starts.append(session)
        if len(quick_starts) >= QUICK_START_LIMIT:
            break
    return quick_starts


def select_recent_dashboard_sessions(sessions):
    selected = []
    active_dates = []
    newest_date = None
    newest_day_count = 0

    for session in sessions:
        if not session.end_time:
            continue
        session_date = timezone.localtime(session.end_time).date()
        if newest_date is None:
            newest_date = session_date
            active_dates.append(session_date)
        if session_date == newest_date:
            selected.append(session)
            newest_day_count += 1
            continue
        if newest_day_count >= RECENT_SESSION_EXPANSION_THRESHOLD:
            break
        if session_date not in active_dates:
            if len(active_dates) >= RECENT_SESSION_DAY_LIMIT:
                break
            active_dates.append(session_date)
        if len(selected) >= RECENT_SESSION_EXPANSION_LIMIT:
            break
        selected.append(session)
    return selected


def get_recent_dashboard_sessions(user):
    sessions = (
        Sessions.objects.filter(user=user, end_time__isnull=False)
        .select_related("project")
        .defer("project__description")
        .order_by("-end_time", "-id")
    )
    return select_recent_dashboard_sessions(sessions.iterator(chunk_size=100))


def on_this_day(sessions, today):
    """Finished sessions started on this calendar day in earlier years.

    Newest year first, as (date, sessions in the order they happened); years
    with nothing that day are left out.
    """
    sessions = sessions.filter(end_time__isnull=False)
    first = sessions.aggregate(first=Min("start_time"))["first"]
    if first is None:
        return []
    days = Q()
    for year in range(timezone.localtime(first).year, today.year):
        try:
            day = today.replace(year=year)
        except ValueError:  # 29 February
            continue
        days |= Q(
            start_time__gte=timezone.make_aware(datetime.combine(day, time.min)),
            start_time__lt=timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min)),
        )
    if not days:
        return []
    by_date = {}
    for session in sessions.filter(days).order_by("start_time", "id"):
        by_date.setdefault(timezone.localtime(session.start_time).date(), []).append(session)
    return sorted(by_date.items(), reverse=True)


def build_dashboard_timeline(
    user,
    range_key=DEFAULT_RANGE,
    *,
    start_date=None,
    end_date=None,
    context=None,
):
    return build_timeline(
        user,
        range_key,
        end_day=end_date,
        start_day=start_date,
        context=context,
    )


def build_dashboard(user, *, context=None, now=None) -> dict:
    stop_expired_timers(user, now=now)
    now = now or timezone.now()

    commitments_data = []
    commitments = Commitment.objects.filter(user=user, active=True).select_related(
        "project", "subproject", "context", "tag"
    )
    for commitment in commitments:
        reconcile_commitment(commitment)
        progress = get_commitment_progress(commitment)
        streak = calculate_commitment_streak(commitment)
        commitments_data.append(
            {"commitment": commitment, "progress": progress, "streak": streak}
        )
    commitments_data.sort(key=lambda item: item["progress"]["percentage"])

    recent_sessions = get_recent_dashboard_sessions(user)
    local_today = timezone.localdate(now)
    today_start = timezone.make_aware(datetime.combine(local_today, time.min))
    week_start = today_start - timedelta(days=local_today.weekday())
    summary_totals = session_minute_totals_since(
        user,
        today_total=today_start,
        week_total=week_start,
    )

    # Quick starts only need each subproject's identity and name.
    subprojects = Prefetch("subprojects", queryset=SubProjects.objects.only("id", "name"))
    active_timers = (
        Sessions.objects.filter(user=user, end_time__isnull=True)
        .select_related("project")
        .defer("project__description")
        .prefetch_related(subprojects)
    )
    if context is not None:
        active_timers = filter_by_active_context(active_timers, context)
    visible_timers = list(active_timers[:6])
    active_timers_count = active_timers.count() if len(visible_timers) > 5 else len(visible_timers)
    active_timers = visible_timers[:5]

    quick_start_source = (
        Sessions.objects.filter(user=user, end_time__isnull=False)
        .select_related("project")
        .only("project__name")
        .prefetch_related(subprojects)
        .order_by("-end_time")[:QUICK_START_LOOKBACK]
    )

    health_projects = Projects.objects.filter(user=user)
    if context is not None:
        health_projects = filter_by_active_context(health_projects, context)

    return {
        "project_health": project_health(health_projects, today=local_today, now=now),
        "daily_streak": calculate_daily_activity_streak(user, days=30),
        "commitments_data": commitments_data,
        "recent_sessions": recent_sessions,
        "grouped_sessions": group_sessions_by_date(recent_sessions),
        **summary_totals,
        "active_timers_count": active_timers_count,
        "active_timers": active_timers,
        "timeline": build_dashboard_timeline(user),
        "quick_starts": build_quick_starts(quick_start_source, active_timers),
    }
