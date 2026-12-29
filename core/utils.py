import json
import zlib
import base64
import time
from django.db import OperationalError
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from collections import defaultdict
from django.db.models import Max, Min, QuerySet
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.conf import settings
from django.http import HttpRequest
from dateutil.relativedelta import relativedelta
from core.models import Sessions, Projects, Context, Tag
from core.search import is_truthy, search_sessions


ACTIVE_CONTEXT_SESSION_KEY = "active_context_id"
ZIPJSON_KEY = "base64(zip(o))"


def user_timezone(user):
    """The timezone in the user's profile, or the server's if it can't be used."""
    name = getattr(getattr(user, "profile", None), "timezone", None)
    try:
        return ZoneInfo(name or settings.TIME_ZONE)
    except (TypeError, ValueError, ZoneInfoNotFoundError):
        return ZoneInfo(settings.TIME_ZONE)


def stop_expired_timers(user=None, now=None):
    """Close active sessions whose optional auto-stop deadline has passed."""
    now = now or timezone.now()
    sessions = Sessions.objects.filter(
        end_time__isnull=True,
        auto_stop_at__isnull=False,
        auto_stop_at__lte=now,
    )
    if user is not None:
        sessions = sessions.filter(user=user)

    from core.services import SessionMutationService

    for attempt in range(8):
        try:
            session_ids = list(sessions.order_by("auto_stop_at", "pk").values_list("pk", flat=True))
            break
        except OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt == 7:
                raise
            time.sleep(0.02 * (attempt + 1))

    stopped = []
    for session_id in session_ids:
        # Re-check the deadline under the session row lock.  A manual stop (or
        # another worker's auto-stop) may have won after the candidate query.
        stopped_session = SessionMutationService.auto_stop_session(session_id, now=now)
        if stopped_session is not None:
            stopped.append(stopped_session)

    return stopped


def parse_date_or_datetime(date_str):
    """
    Parse an ISO-8601 string, or one in %m-%d-%Y, %m-%d-%Y %H:%M:%S, %Y-%m-%d or
    %Y-%m-%d %H:%M:%S. Raises ValueError for anything else.
    """
    iso_dt = parse_datetime(date_str)
    if iso_dt is not None:
        return iso_dt

    date_formats = ["%m-%d-%Y", "%m-%d-%Y %H:%M:%S", "%Y-%m-%d", "%Y-%m-%d %H:%M:%S"]
    for fmt in date_formats:
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            continue
    raise ValueError(f"Date string '{date_str}' is not in a recognized format")


def get_active_context(
    request: HttpRequest, override_context_id: str | None = None
) -> tuple[Context | None, str]:
    """
    Resolve the active context for this request.

    Returns (context_or_none, mode) where mode is 'all' or 'single'.
    If override_context_id is provided (e.g. from an explicit query param),
    it takes precedence over the session-stored value.

    override_context_id may be either:
      - a numeric context id
      - a context name (case-insensitive)
      - 'all'
    """
    context_id = override_context_id

    if context_id is None:
        # The session is the immediate browser override. A fresh browser
        # session falls back to the durable profile preference, so the header
        # switch survives logging in on another device. API requests never
        # inherit it: the CLI, MCP and web app state their scope explicitly.
        if ACTIVE_CONTEXT_SESSION_KEY in request.session:
            context_id = request.session.get(ACTIVE_CONTEXT_SESSION_KEY)
        elif not getattr(request, "path", "").startswith("/api/"):
            context_id = getattr(
                getattr(request.user, "profile", None), "active_context_id", None
            )

    if not context_id or str(context_id).lower() == "all":
        return None, "all"

    # Try ID first, then name.
    try:
        context = Context.objects.get(id=int(context_id), user=request.user)
        return context, "single"
    except (Context.DoesNotExist, ValueError, TypeError):
        pass

    name = str(context_id).strip()
    matches = Context.objects.filter(name__iexact=name, user=request.user)
    try:
        # Names can differ only in case, so an exact match goes first.
        context = matches.filter(name=name).first() or matches.first()
    except ValueError:  # PostgreSQL refuses a NUL in the name
        context = None
    return context, "single" if context else "all"


def set_active_context(request: HttpRequest, context_id: str | None) -> None:
    """
    Persist the active context selection into the session.
    Use 'all' or None to represent the All Contexts state.
    """
    if not context_id or str(context_id).lower() == "all":
        request.session[ACTIVE_CONTEXT_SESSION_KEY] = "all"
    else:
        request.session[ACTIVE_CONTEXT_SESSION_KEY] = str(context_id)


def filter_by_context(
    data: QuerySet[Projects | Sessions], context: Context | None
) -> QuerySet:
    """Keep only rows belonging to the context, or every row when there is none."""
    if context is None:
        return data
    if data.model is Projects:
        return data.filter(context=context)
    return data.filter(project__context=context)


def requested_similarity(params):
    """A page's ?similarity= cutoff, or None when absent or invalid (then the
    account's default applies)."""
    from core.services.semantic_search import parse_similarity

    try:
        return parse_similarity(params.get("similarity"))
    except (TypeError, ValueError):
        return None


def filter_sessions_by_params(
    sessions: QuerySet[Sessions], params, *, user, outcome=None
) -> QuerySet:
    search_term = params.get("search")
    project_name = params.get("project_name")
    start_date = params.get("start_date")
    end_date = params.get("end_date")
    note_snippet = params.get("note_snippet")
    tags = _param_list(params, "tags")

    if project_name:
        sessions = sessions.filter(project__name__icontains=project_name)

    if start_date:
        try:
            start_dt = parse_date_or_datetime(start_date)
            sessions = sessions.filter(end_time__gte=timezone.make_aware(start_dt))
        except (ValueError, TypeError):
            pass

    if end_date:
        try:
            end_dt = parse_date_or_datetime(end_date)
            # Add one day to include all sessions on that day
            end_dt += timedelta(days=1)
            sessions = sessions.filter(end_time__lt=timezone.make_aware(end_dt))
        except (ValueError, TypeError):
            pass

    if note_snippet:
        sessions = sessions.filter(note__icontains=note_snippet)

    tags = _numeric_ids(tags)
    if tags:
        sessions = sessions.filter(project__tags__id__in=tags).distinct()

    # The project picker is either an allow-list or a deny-list. Both can
    # arrive together (an old link carrying ?exclude_projects= alongside a new
    # ?include_projects=), and the order is the rule the commitment rules
    # already use: include narrows the field first, then exclude subtracts.
    include_ids = _numeric_ids(_param_list(params, "include_projects"))
    if include_ids:
        sessions = sessions.filter(project__id__in=include_ids)

    exclude_ids = _numeric_ids(_param_list(params, "exclude_projects"))
    if exclude_ids:
        sessions = sessions.exclude(project__id__in=exclude_ids)

    # Last, because "related" (Insights "Include related") draws its
    # meaning-based matches from everything the other filters left.
    if search_term:
        sessions = search_sessions(
            sessions,
            search_term,
            user=user,
            related=is_truthy(params.get("related")),
            cutoff=requested_similarity(params),
            outcome=outcome,
        )

    return sessions


def _param_list(params, key) -> list:
    """Read a repeated query param off either a QueryDict or a plain dict.

    ``filter_sessions_by_params`` is called with the chart report's query
    params and with a stored filter dict from the Insights chats.
    """
    if hasattr(params, "getlist"):
        return params.getlist(key)
    values = params.get(key) or []
    if isinstance(values, str):
        return [values]
    return list(values)


def _numeric_ids(values) -> list[int]:
    """Keep only the values that can be primary keys.

    `?tags=abc` reaching the ORM would raise ValueError and turn a typo in the
    URL bar into a 500, so junk is ignored like an unparseable date.
    """
    ids = []
    for value in values:
        try:
            ids.append(int(value))
        except (TypeError, ValueError):
            continue
    return ids


def session_exists(
    user,
    project,
    start_time,
    end_time,
    subproject_names,
    time_tolerance,
) -> bool:
    """
    Whether the project already has a session with these start and end times
    (within the tolerance) and these subprojects, ignoring case. The note is not
    compared, since it may have been edited since.
    """
    subproject_names_lower = {name.lower() for name in subproject_names}

    matching_sessions = Sessions.objects.filter(
        user=user,
        project=project,
        start_time__range=(start_time - time_tolerance, start_time + time_tolerance),
        end_time__range=(end_time - time_tolerance, end_time + time_tolerance),
    )

    for session in matching_sessions:
        session_subproject_names = {
            name.lower() for name in session.subprojects.values_list("name", flat=True)
        }
        if subproject_names_lower == session_subproject_names:
            return True

    return False


def sessions_get_earliest_latest(sessions) -> tuple[datetime, datetime]:
    aggregated_times = sessions.aggregate(
        earliest_start=Min("start_time"), latest_end=Max("end_time")
    )
    return aggregated_times["earliest_start"], aggregated_times["latest_end"]


def _normalize_tags_payload(tags_payload) -> list[dict]:
    """
    Accepts:
      - ["tag1", "tag2"]
      - [{"name": "tag1", "color": "#fff"}, ...]
      - "tag1, tag2"
    Returns a list of dicts: [{"name": "...", "color": ...}, ...]
    """
    if not tags_payload:
        return []

    if isinstance(tags_payload, str):
        parts = [p.strip() for p in tags_payload.split(",")]
        return [{"name": p, "color": None} for p in parts if p]

    if isinstance(tags_payload, list):
        normalized = []
        for item in tags_payload:
            if isinstance(item, str):
                name = item.strip()
                if name:
                    normalized.append({"name": name, "color": None})
            elif isinstance(item, dict):
                name = str(item.get("name", "")).strip()
                if name:
                    normalized.append({"name": name, "color": item.get("color")})
        return normalized

    return []


def apply_context_and_tags_to_project(
    *,
    user,
    project: Projects,
    project_data: dict,
    merge: bool,
) -> None:
    """
    Apply the file's Context + Tags to a project; older exports lack the keys.

    merge=False: treat incoming data as authoritative (set/clear)
    merge=True:  do not overwrite existing context; union tags
    """
    if "Context" in project_data:
        context_name = (project_data.get("Context") or "").strip()

        if context_name:
            ctx, _ = Context.objects.get_or_create(
                user=user,
                name=context_name,
            )
        else:
            ctx = None

        if not merge:
            project.context = ctx
            project.save(update_fields=["context"])
        elif project.context_id is None and ctx is not None:
            project.context = ctx
            project.save(update_fields=["context"])

    if "Tags" in project_data:
        tag_objs = []
        for t in _normalize_tags_payload(project_data["Tags"]):
            tag, _ = Tag.objects.get_or_create(
                user=user,
                name=t["name"],
                defaults={"color": t["color"]},
            )
            tag_objs.append(tag)

        if not merge:
            project.tags.set(tag_objs)  # authoritative (can clear)
        else:
            project.tags.add(*tag_objs)  # union


def build_project_json_from_sessions(sessions, autumn_compatible=False, include_media=False):
    """
    Build the nested export‐JSON given a flat iterable of Session instances.
    Only subprojects that actually appear in those sessions are emitted.
    """
    if include_media:
        from django.db.models import prefetch_related_objects
        prefetch_related_objects(sessions, "media")
    projects_data = {}
    sessions_by_project = defaultdict(list)
    for sess in reversed(sessions):
        sessions_by_project[sess.project.name].append(sess)

    for project_name, sess_list in sessions_by_project.items():
        project_obj = sess_list[0].project

        history = []
        total_proj_minutes = 0
        for s in sess_list:
            total_proj_minutes += s.duration
            history.append(
                {
                    "Date": timezone.localtime(s.end_time).strftime("%m-%d-%Y"),
                    "Start Time": timezone.localtime(s.start_time).strftime("%H:%M:%S"),
                    "End Time": timezone.localtime(s.end_time).strftime("%H:%M:%S"),
                    "Sub-Projects": [sp.name for sp in s.subprojects.all()],
                    "Duration": s.duration,
                    "Note": s.note or "",
                    **({"Attachments": [{"format": m.mime, "caption": m.caption, "duration_ms": m.duration_ms,
                                       "transcribed": m.transcribed} for m in s.media.all()]}
                       if include_media and s.media.all() else {}),
                }
            )

        sub_sessions = defaultdict(list)
        for s in sess_list:
            for sp in s.subprojects.all():
                sub_sessions[sp.name].append((s, sp))

        subprojects_data = {}
        for sub_name, sess_and_sp in sub_sessions.items():
            sess_and_sp.sort(key=lambda pair: pair[0].end_time)
            total_sub_minutes = sum(s.duration for s, _ in sess_and_sp)

            if autumn_compatible:
                subprojects_data[sub_name] = total_sub_minutes
            else:
                first_s, first_sp = sess_and_sp[0]
                last_s, _ = sess_and_sp[-1]
                subprojects_data[sub_name] = {
                    "Start Date": timezone.localtime(first_s.end_time).strftime(
                        "%m-%d-%Y"
                    ),
                    "Last Updated": timezone.localtime(last_s.end_time).strftime(
                        "%m-%d-%Y"
                    ),
                    "Total Time": total_sub_minutes,
                    "Description": first_sp.description or "",
                }

        projects_data[project_name] = {
            "Start Date": history[0]["Date"],
            "Last Updated": history[-1]["Date"],
            "Total Time": total_proj_minutes,
            "Status": project_obj.status,
            "Description": project_obj.description or "",
            # Keep CLI compatibility: only emit these when not autumn_compatible
            **(
                {}
                if autumn_compatible
                else {
                    "Context": project_obj.context.name if project_obj.context else "",
                    "Tags": [t.name for t in project_obj.tags.all()],
                }
            ),
            "Sub Projects": subprojects_data,
            "Session History": history,
        }

    return projects_data


def json_compress(j):
    return {
        ZIPJSON_KEY: base64.b64encode(
            zlib.compress(json.dumps(j).encode("utf-8"))
        ).decode("ascii")
    }


def json_decompress(content: dict | str) -> dict:
    """Undo ``json_compress``; a document that isn't compressed comes back as is."""
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except ValueError:
            raise RuntimeError("Could not interpret the contents")

    if not isinstance(content, dict) or set(content) != {ZIPJSON_KEY}:
        return content
    return json.loads(zlib.decompress(base64.b64decode(content[ZIPJSON_KEY])))


def get_period_bounds(
    period: str, reference_date: datetime = None
) -> tuple[datetime, datetime]:
    """
    Calculate the start and end datetime for a given period.

    :param period: One of 'daily', 'weekly', 'fortnightly', 'monthly', 'quarterly', 'yearly'
    :param reference_date: The date to calculate bounds for (defaults to now)
    :return: Tuple of (start, end) as timezone-aware datetimes
    """
    if reference_date is None:
        reference_date = timezone.now()

    if timezone.is_naive(reference_date):
        reference_date = timezone.make_aware(reference_date)

    # Periods are boundaries in the USER'S day, so the date has to be read in
    # the active timezone, not off the UTC instant.
    ref_date = timezone.localtime(reference_date).date()

    if period == "daily":
        start_date = ref_date
        end_date = ref_date + timedelta(days=1)

    elif period == "weekly":
        # Week starts on Monday
        days_since_monday = ref_date.weekday()
        start_date = ref_date - timedelta(days=days_since_monday)
        end_date = start_date + timedelta(days=7)

    elif period == "fortnightly":
        # Counted from a fixed Monday: ISO week numbers restart every year, so
        # their odd weeks are not always two weeks apart.
        start_date = ref_date - timedelta(days=(ref_date - date(2021, 1, 4)).days % 14)
        end_date = start_date + timedelta(days=14)

    elif period == "monthly":
        start_date = ref_date.replace(day=1)
        end_date = start_date + relativedelta(months=1)

    elif period == "quarterly":
        # Q1: Jan-Mar, Q2: Apr-Jun, Q3: Jul-Sep, Q4: Oct-Dec
        quarter_month = ((ref_date.month - 1) // 3) * 3 + 1
        start_date = ref_date.replace(month=quarter_month, day=1)
        end_date = start_date + relativedelta(months=3)

    elif period == "yearly":
        start_date = ref_date.replace(month=1, day=1)
        end_date = start_date + relativedelta(years=1)

    else:
        raise ValueError(f"Unknown period: {period}")

    start = timezone.make_aware(datetime.combine(start_date, datetime.min.time()))
    end = timezone.make_aware(datetime.combine(end_date, datetime.min.time()))

    return start, end


def calculate_daily_activity_streak(user, days: int = 14) -> dict:
    """
    Consecutive days with any logged time, and the last ``days`` days (oldest
    first) for the activity calendar.
    """
    today = timezone.localdate()

    # Dates in the active timezone.
    sessions = Sessions.objects.filter(
        user=user, end_time__isnull=False
    )
    active_dates = set(sessions.dates("end_time", "day"))

    current_streak = 0
    check_date = today

    # If no activity today, start checking from yesterday
    if today not in active_dates:
        check_date = today - timedelta(days=1)

    while check_date in active_dates:
        current_streak += 1
        check_date -= timedelta(days=1)

    recent_days = []
    for i in range(days - 1, -1, -1):
        day = today - timedelta(days=i)
        recent_days.append(
            {"date": day, "active": day in active_dates, "weekday": day.weekday()}
        )

    return {"current_streak": current_streak, "recent_days": recent_days}
