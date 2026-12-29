from core.models import Sessions
from core.utils import filter_sessions_by_params, get_active_context
from django.shortcuts import get_object_or_404

from llm_insights.models import LLMChat
from core.services.semantic_search import RelatedOutcome


FILTER_FIELDS = (
    "search",
    "related",
    "similarity",
    "project_name",
    "start_date",
    "end_date",
    "note_snippet",
    "context",
    "tags",
    "include_projects",
    "exclude_projects",
)


def request_filters(data):
    """The filters in validated request data, in the form chats store them
    (every value a string), or None when the request names none."""
    filters = {key: data[key] for key in FILTER_FIELDS if key in data}
    if not filters:
        return None
    if "context" in filters:
        filters["context"] = filters["context"] or "all"
    if filters.get("related"):
        filters["related"] = "on"
    return {
        key: [str(item) for item in value] if isinstance(value, list) else str(value)
        for key, value in filters.items()
        if value
    }


def filter_insights_sessions(request, current_filters, outcome):
    """Apply the one session-selection pipeline used by Insights streaming."""
    user = request.user
    queryset = (
        Sessions.objects.filter(end_time__isnull=False, user=user)
        .select_related("project", "project__context")
        .prefetch_related("subprojects", "project__tags", "media")
        .order_by("-end_time", "-pk")
    )
    context_filter = current_filters["context"] or "all"
    try:
        context_id = int(context_filter)
    except ValueError:
        context_id = None
    if context_id is not None:
        # Numeric filters are saved IDs. A deleted ID cannot match a name.
        queryset = queryset.filter(project__context_id=context_id, project__context__user=user)
    else:
        context, _ = get_active_context(request, override_context_id=context_filter)
        if context is not None:
            queryset = queryset.filter(project__context=context)
        elif context_filter.lower() != "all":
            return queryset.none()
    return filter_sessions_by_params(queryset, current_filters, user=user, outcome=outcome)


def build_post_context(request, data):
    """The chat, filters and sessions a request is about. A request that names
    no filters keeps the ones stored with its chat."""
    user = request.user
    chat_obj = None
    if data.get("chat_id"):
        chat_obj = get_object_or_404(LLMChat, id=data["chat_id"], user=user)

    current_filters = request_filters(data)
    is_filtering = current_filters is not None
    if not is_filtering:
        current_filters = dict(chat_obj.filters or {}) if chat_obj else {}
    if not chat_obj and not current_filters.keys() - {"related"}:
        start_date, end_date = user.profile.insights_default_filter_date_range()
        current_filters["start_date"] = start_date.isoformat()
        current_filters["end_date"] = end_date.isoformat()

    needs_context_confirmation = bool(chat_obj and not is_filtering and "context" not in current_filters)
    if "context" not in current_filters and not needs_context_confirmation:
        context, _ = get_active_context(request)
        current_filters["context"] = str(context.pk) if context else "all"

    request._related_outcome = RelatedOutcome()
    sessions = [] if needs_context_confirmation else list(
        filter_insights_sessions(request, current_filters, request._related_outcome)
    )

    return {
        "sessions": sessions,
        "needs_context_confirmation": needs_context_confirmation,
        "chat_obj": chat_obj,
        "current_filters": current_filters,
        "is_filtering": is_filtering,
    }
