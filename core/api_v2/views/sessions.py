import logging
from statistics import median

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.api_v2.exceptions import V2APIView, _envelope, related_outcome
from core.api_v2.filters import SessionFilterSpec
from core.api_v2.serializers import (
    CommitmentHistoryWarningSerializer,
    RelatedSummarySerializer,
    ResourceIncludeQuerySerializer,
    SessionBestMatchOrderQuerySerializer,
    SessionBestMatchOrderResponseSerializer,
    SessionListQuerySerializer,
    SessionListResponseSerializer,
    SessionPatchRequestSerializer,
    SessionRelatedSummaryQuerySerializer,
    SessionResourceSerializer,
    SessionSplitRequestSerializer,
    SessionSplitResponseSerializer,
    SessionTrackRequestSerializer,
)
from core.models import RecommendationUsage
from core.search import DIRECT, RELATED, SESSION_ORDER
from core.services import UNSET, SessionMutationService, StaleVersionError, rerank
from core.services.recommendation_usage import collect_attempts, provider_attempt
from core.services.semantic_search import matching_passages, session_texts
from core.session_canonical import canonical_existing_session

from .base import (
    IF_MATCH_PARAMETER,
    _add_session_reading,
    _canonical_track_payload,
    _check_session_reading,
    _commitment_history_unaffected,
    _even_allocation_pairs,
    _explicit_allocation_pairs,
    _get_session,
    _parse_if_match,
    _related_summary,
    _resolve_project,
    _resolve_subprojects,
    _serialize,
    _session_queryset,
    _set_session_reading,
    _validate_not_future,
    _version_conflict,
)

logger = logging.getLogger(__name__)


def _list_rows(request, rows, *, searching, include_note, include_note_html):
    """List rows; a search tags each match, and a related one with a note
    also carries the passage it matched on."""
    passages = {}
    if searching and (include_note or include_note_html):
        related = [session for session, match in rows if match == RELATED]
        passages = matching_passages(request.user, related, related_outcome(request).query_embedding)
    out = _serialize(
        [session for session, _ in rows], many=True,
        include_note=include_note, include_note_html=include_note_html,
    )
    if searching:
        for row, (session, match) in zip(out, rows):
            row["match"] = match
            if session.pk in passages:
                row["match_passage"] = passages[session.pk]
    return out


class SessionsView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="sessions_list",
        parameters=[SessionListQuerySerializer],
        responses=SessionListResponseSerializer,
    )
    def get(self, request):
        pagination = SessionListQuerySerializer(
            data={
                key: request.query_params[key]
                for key in ("limit", "offset", "include", "ordering")
                if key in request.query_params
            }
        )
        pagination.is_valid(raise_exception=True)
        limit = pagination.validated_data["limit"]
        offset = pagination.validated_data["offset"]
        include = set(pagination.validated_data.get("include", []))
        include_note = "note" in include
        include_note_html = "note_html" in include

        spec = SessionFilterSpec.from_query_params(request.query_params, request.user)
        # The Sessions page's search (core.search.rank_sessions), so equivalent
        # requests return the same sessions in the same order.
        search = spec.rank(
            _session_queryset(request.user).filter(end_time__isnull=False),
            user=request.user,
            outcome=related_outcome(request),
            best=pagination.validated_data["ordering"] == "best",
        )
        if pagination.validated_data["ordering"] == "newest":
            queryset = search.combined().order_by(*SESSION_ORDER)
            total = queryset.count()
            related = set(search.related_ids)
            rows = [
                (session, RELATED if session.pk in related else DIRECT)
                for session in queryset[offset : offset + limit]
            ]
        else:
            total = search.total
            rows = search.page(offset, limit)
        sessions = _list_rows(
            request, rows, searching=spec.search is not None, include_note=include_note, include_note_html=include_note_html
        )
        return Response({"count": len(sessions), "total": total, "sessions": sessions})

    @extend_schema(
        request=SessionTrackRequestSerializer,
        responses={
            200: SessionResourceSerializer,
            201: SessionResourceSerializer,
        },
    )
    def post(self, request):
        serializer = SessionTrackRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        project = _resolve_project(request.user, data["project_id"])
        if "subproject_allocations" in data:
            allocations = _explicit_allocation_pairs(
                request.user, project, data["subproject_allocations"]
            )
            subprojects = [subproject for subproject, _ in allocations]
        else:
            subprojects = _resolve_subprojects(
                request.user, project, data.get("subproject_ids", [])
            )
            allocations = _even_allocation_pairs(subprojects)
        if data["end"] < data["start"]:
            raise ValidationError({"end": ["End must be on or after start."]})
        _validate_not_future(data["end"], "end")
        _check_session_reading(project, data.get("reading"))

        if "uuid" in data:
            existing = _session_queryset(request.user).filter(uuid=data["uuid"]).first()
            if existing is not None:
                if canonical_existing_session(existing) == _canonical_track_payload(
                    project, allocations, data
                ):
                    return Response(_serialize(existing), status=status.HTTP_200_OK)
                return Response(
                    _envelope(
                        "uuid_conflict",
                        "The UUID is already assigned to different session content.",
                        {"current": _serialize(existing)},
                    ),
                    status=status.HTTP_409_CONFLICT,
                )

        fields = {
            "user": request.user,
            "project": project,
            "allocations": allocations,
            "start_time": data["start"],
            "end_time": data["end"],
            "note": data.get("note"),
        }
        if "uuid" in data:
            fields["uuid"] = data["uuid"]
        with transaction.atomic():
            session = SessionMutationService.create_session(**fields)
            _add_session_reading(session, data.get("reading"))
        return Response(_serialize(session), status=status.HTTP_201_CREATED)


class SessionBestMatchOrderView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="sessions_best_match_order_retrieve",
        parameters=[SessionBestMatchOrderQuerySerializer],
        responses=SessionBestMatchOrderResponseSerializer,
    )
    def get(self, request):
        query = SessionBestMatchOrderQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        include = set(query.validated_data.get("include", []))
        spec = SessionFilterSpec.from_query_params(request.query_params, request.user)
        outcome = related_outcome(request)
        search = spec.rank(
            _session_queryset(request.user).filter(end_time__isnull=False),
            user=request.user, outcome=outcome, best=True,
        )
        rows = search.page(0, rerank.LIMIT)
        reranked, added = False, 0
        depth = request.user.profile.search_ranker
        # included confirms AI access, fresh vectors and a successful query
        # embedding. No candidate text is sent without all three.
        if depth in {"top", "near"} and outcome.included and rows:
            api_key = request.user.profile.get_api_key("openai")
            if api_key:
                ids = [session.pk for session, _ in rows]
                near = search.near_ids[:rerank.NEAR_MISS_POOL] if depth == "near" else []
                texts = session_texts(search.sessions.filter(pk__in=ids + near))
                with collect_attempts() as attempts:
                    try:
                        with provider_attempt("luna-search", rerank.MODEL, effort=depth, auth_route="api_key"):
                            scores = rerank.decision_scores(
                                spec.search, [(pk, texts[pk]) for pk in ids + near], api_key=api_key,
                            )
                        admitted = [pk for pk in near if scores[pk] is not None
                                    and scores[pk] >= rerank.NEAR_MISS_THRESHOLD]
                        answered = [score for score in scores.values() if score is not None]
                        neutral = median(answered) if answered else 0
                        best_order = sorted(ids + admitted, key=lambda pk: -outcome.session_scores.get(pk, -2))
                        ordered = sorted(best_order, key=lambda pk: -(scores[pk] if scores[pk] is not None else neutral))
                        found = {session.pk: (session, match) for session, match in rows}
                        found.update((session.pk, (session, RELATED)) for session in search.related_sessions(admitted))
                        rows = [found[pk] for pk in ordered]
                        reranked, added = True, len(admitted)
                    except Exception as exc:
                        logger.warning("Best match AI ordering failed (%s); retaining similarity order", type(exc).__name__)
                    finally:
                        RecommendationUsage.objects.bulk_create([
                            RecommendationUsage(user=request.user, **attempt) for attempt in attempts
                        ])
        sessions = _list_rows(
            request, rows, searching=spec.search is not None, include_note="note" in include, include_note_html="note_html" in include
        )
        return Response({"reranked": reranked, "added": added, "sessions": sessions})


class SessionRelatedSummaryView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="sessions_related_summary_retrieve",
        parameters=[SessionRelatedSummaryQuerySerializer],
        responses=RelatedSummarySerializer,
    )
    def get(self, request):
        spec = SessionFilterSpec.from_query_params(request.query_params, request.user)
        outcome = related_outcome(request)
        outcome.collect_scores = True
        spec.rank(
            _session_queryset(request.user).filter(end_time__isnull=False),
            user=request.user,
            outcome=outcome,
            related=True,
        )
        return Response(_related_summary(request.user, outcome, spec.similarity))


class SessionSplitView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="sessions_split",
        request=SessionSplitRequestSerializer,
        parameters=[IF_MATCH_PARAMETER],
        responses={200: SessionSplitResponseSerializer},
    )
    def post(self, request, session_id):
        session = _get_session(request.user, session_id)
        expected_version = _parse_if_match(request)
        serializer = SessionSplitRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        halves = {}
        for half in ("first", "second"):
            given = data.get(half) or {}
            project = (
                _resolve_project(request.user, given["project_id"])
                if "project_id" in given
                else session.project
            )
            halves[f"{half}_project"] = project
            if "subproject_allocations" in given:
                halves[f"{half}_allocations"] = _explicit_allocation_pairs(
                    request.user, project, given["subproject_allocations"]
                )
        try:
            first, second = SessionMutationService.split_session(
                session.pk,
                user=request.user,
                at=data["at"],
                note_to=data["note_to"],
                expected_version=expected_version,
                **halves,
            )
        except StaleVersionError as exc:
            return _version_conflict(exc.current)
        except DjangoValidationError as exc:
            raise ValidationError(
                exc.message_dict if hasattr(exc, "message_dict") else {"non_field_errors": exc.messages}
            ) from exc
        return Response(
            {
                "first": _serialize(_get_session(request.user, first.pk)),
                "second": _serialize(_get_session(request.user, second.pk)),
            }
        )


class SessionDetailView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="sessions_retrieve",
        parameters=[ResourceIncludeQuerySerializer],
        responses=SessionResourceSerializer,
    )
    def get(self, request, session_id):
        query_data = {}
        if "include" in request.query_params:
            query_data["include"] = request.query_params["include"]
        query = ResourceIncludeQuerySerializer(data=query_data)
        query.is_valid(raise_exception=True)
        include = set(query.validated_data.get("include", []))
        return Response(
            _serialize(
                _get_session(request.user, session_id),
                include_note_html="note_html" in include,
            )
        )

    @extend_schema(
        request=SessionPatchRequestSerializer,
        parameters=[IF_MATCH_PARAMETER],
        responses={200: SessionResourceSerializer},
    )
    def patch(self, request, session_id):
        session = _get_session(request.user, session_id)
        expected_version = _parse_if_match(request)

        serializer = SessionPatchRequestSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        project = (
            _resolve_project(request.user, data["project_id"])
            if "project_id" in data
            else session.project
        )
        allocations = UNSET
        if "subproject_allocations" in data:
            allocations = _explicit_allocation_pairs(
                request.user, project, data["subproject_allocations"]
            )
        elif "subproject_ids" in data:
            subprojects = _resolve_subprojects(
                request.user, project, data["subproject_ids"]
            )
            allocations = _even_allocation_pairs(subprojects)
        elif "project_id" in data:
            _resolve_subprojects(
                request.user,
                project,
                [link.subproject_id for link in session.subproject_links.all()],
            )

        start_time = data.get("start", session.start_time)
        end_time = data.get("end", session.end_time)
        if end_time is not None and end_time < start_time:
            raise ValidationError({"end": ["End must be on or after start."]})
        if end_time is not None:
            _validate_not_future(end_time, "end")
        if data.get("reading") is not None:
            _check_session_reading(project, data["reading"])
            if end_time is None:
                raise ValidationError({"reading": ["Stop the timer to log a reading with it."]})
        history_unaffected = _commitment_history_unaffected(
            request.user,
            (session.start_time, session.end_time, start_time, end_time),
        )
        try:
            with transaction.atomic():
                session = SessionMutationService.mutate_session(
                    session.pk,
                    user=request.user,
                    project=project if "project_id" in data else UNSET,
                    start_time=data.get("start", UNSET),
                    end_time=data.get("end", UNSET),
                    auto_stop_at=None if "end" in data else UNSET,
                    note=data.get("note", UNSET),
                    allocations=allocations,
                    expected_version=expected_version,
                )
                if "reading" in data:
                    _set_session_reading(session, data["reading"])
                    session = _get_session(request.user, session.pk)
        except StaleVersionError as exc:
            return _version_conflict(exc.current)
        payload = _serialize(session)
        if history_unaffected:
            payload["commitment_history_unaffected"] = True
        return Response(payload, status=status.HTTP_200_OK)

    @extend_schema(
        request=None,
        parameters=[IF_MATCH_PARAMETER],
        responses={
            200: CommitmentHistoryWarningSerializer,
            204: OpenApiResponse(description="Session deleted."),
        },
    )
    def delete(self, request, session_id):
        session = (
            _session_queryset(request.user)
            .filter(pk=session_id)
            .first()
        )
        if session is None:
            return Response(status=status.HTTP_204_NO_CONTENT)
        expected_version = _parse_if_match(request)
        history_unaffected = _commitment_history_unaffected(
            request.user, (session.start_time, session.end_time)
        )
        try:
            SessionMutationService.delete_session(
                session.pk, user=request.user, expected_version=expected_version
            )
        except StaleVersionError as exc:
            return _version_conflict(exc.current)
        if history_unaffected:
            return Response({"commitment_history_unaffected": True})
        return Response(status=status.HTTP_204_NO_CONTENT)


