import hashlib
from datetime import timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Prefetch, prefetch_related_objects
from django.utils import timezone
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.api_v2.exceptions import V2APIView, _envelope
from core.api_v2.serializers import (
    ResourceIncludeQuerySerializer,
    SessionResourceSerializer,
    TimerListResponseSerializer,
    TimerNoteRequestSerializer,
    TimerReminderListSerializer,
    TimerRestartRequestSerializer,
    TimerStartRequestSerializer,
    TimerStopRequestSerializer,
)
from core.models import Sessions, TimerReminder
from core.services import UNSET, SessionMutationService, StaleVersionError
from core.services.celebrations import (
    capture_timer_stop_progress,
    timer_stop_celebration,
)
from core.services.reminders import create_timer_reminder
from core.utils import filter_by_context, stop_expired_timers

from .base import (
    IF_MATCH_PARAMETER,
    _add_session_reading,
    _check_session_reading,
    _explicit_allocation_pairs,
    _get_session,
    _parse_if_match,
    _requested_context,
    _resolve_project,
    _resolve_subprojects,
    _serialize,
    _session_prefetches,
    _session_queryset,
    _validate_not_future,
    _version_conflict,
)


def _has_whole_lines(text, part):
    """Whether part stands in text as whole lines. "ok" inside "it's ok" is
    not saved, so it is still returned as unsaved."""
    text, part = text.strip(), part.strip()
    start = text.find(part)
    while start != -1:
        end = start + len(part)
        if (start == 0 or text[start - 1] == "\n") and (end == len(text) or text[end] == "\n"):
            return True
        start = text.find(part, start + 1)
    return False


def _unsaved_stop_content(session, payload):
    """What a stop of an already stopped session carries that the session
    doesn't have: a note not in its note, a reading it wasn't logged with.
    Empty for a plain repeat (a replay whose first answer was lost)."""
    unsaved = {}
    note = payload.get("note") if hasattr(payload, "get") else None
    if isinstance(note, str) and note.strip() and not _has_whole_lines(session.note or "", note):
        unsaved["note"] = note
    raw = payload.get("reading") if hasattr(payload, "get") else None
    try:
        reading = None if raw is None or isinstance(raw, bool) else float(raw)
    except (TypeError, ValueError):
        reading = None
    if reading is not None and not any(
        abs(existing.value - reading) < 1e-9 for existing in session.readings.all()
    ):
        unsaved["reading"] = reading
    return unsaved


class TimersView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        parameters=[ResourceIncludeQuerySerializer],
        responses=TimerListResponseSerializer,
    )
    def get(self, request):
        query = ResourceIncludeQuerySerializer(
            data={
                key: request.query_params[key]
                for key in ("include", "context")
                if key in request.query_params
            }
        )
        query.is_valid(raise_exception=True)
        include = set(query.validated_data.get("include", []))
        stop_expired_timers(request.user)
        context = _requested_context(request)
        queryset = (
            Sessions.objects.filter(user=request.user, end_time__isnull=True)
            .select_related("project")
            .defer("project__description")
        )
        if "reminders" in include:
            queryset = queryset.prefetch_related(
                Prefetch(
                    "reminders",
                    queryset=TimerReminder.objects.filter(active=True).order_by(
                        "next_fire_at", "id"
                    ),
                    to_attr="active_reminders",
                )
            )
        timers = list(
            filter_by_context(queryset, context).order_by("-start_time", "-id")
        )
        # Timers in other contexts are hidden, not gone: say how many, so a
        # timer started outside the current context doesn't seem lost.
        outside_context_count = (
            0
            if context is None
            else Sessions.objects.filter(user=request.user, end_time__isnull=True)
            .exclude(pk__in=[timer.pk for timer in timers])
            .count()
        )
        timer_etags = []
        for timer in timers:
            value = f"{timer.pk}:{timer.version}"
            if "reminders" in include:
                value += ":" + ",".join(
                    f"{reminder.pk}:{reminder.next_fire_at.isoformat()}"
                    for reminder in timer.active_reminders
                )
            timer_etags.append(value)
        etag_source = (
            f"{context.pk if context else 'all'}|{','.join(sorted(include))}|{outside_context_count}|"
            + ",".join(timer_etags)
        )
        etag = f'W/"{hashlib.sha256(etag_source.encode()).hexdigest()}"'
        if request.headers.get("If-None-Match") == etag:
            response = Response(status=status.HTTP_304_NOT_MODIFIED)
            response["ETag"] = etag
            return response
        # Unchanged polls need only the timer and reminder versions above.
        prefetch_related_objects(timers, *_session_prefetches())
        response = Response(
            {
                "count": len(timers),
                "outside_context_count": outside_context_count,
                "timers": _serialize(
                    timers, many=True,
                    include_note_html="note_html" in include,
                    include_reminders="reminders" in include,
                ),
            }
        )
        response["ETag"] = etag
        return response

    @extend_schema(
        request=TimerStartRequestSerializer,
        responses={
            200: SessionResourceSerializer,
            201: SessionResourceSerializer,
        },
    )
    def post(self, request):
        if "uuid" in request.data:
            uuid_field = serializers.UUIDField()
            try:
                client_uuid = uuid_field.run_validation(request.data.get("uuid"))
            except serializers.ValidationError as exc:
                raise ValidationError({"uuid": exc.detail}) from exc
            existing = _session_queryset(request.user).filter(uuid=client_uuid).first()
            if existing is not None:
                return Response(_serialize(existing), status=status.HTTP_200_OK)

        serializer = TimerStartRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        project = _resolve_project(request.user, data["project_id"])
        subprojects = _resolve_subprojects(
            request.user, project, data.get("subproject_ids", [])
        )
        start_time = data.get(
            "start", timezone.now().replace(microsecond=0)
        )
        _validate_not_future(start_time, "start")
        fields = {
            "user": request.user,
            "project": project,
            "start_time": start_time,
            "auto_stop_at": None,
            "note": data.get("note"),
            "subprojects": subprojects,
        }
        if "uuid" in data:
            fields["uuid"] = data["uuid"]
        if "stop_after_minutes" in data:
            fields["auto_stop_at"] = start_time + timedelta(
                minutes=data["stop_after_minutes"]
            )
        fields["notify_on_auto_stop"] = data.get("notify_on_auto_stop", False)
        try:
            with transaction.atomic():
                session = SessionMutationService.create_session(**fields)
                reminder = data.get("reminder")
                if reminder:
                    create_timer_reminder(
                        user=request.user,
                        session=session,
                        mode=reminder["mode"],
                        amount=reminder.get("amount"),
                        unit=reminder.get("unit"),
                        at=reminder.get("at"),
                        message=reminder.get("message", ""),
                    )
        except DjangoValidationError as exc:
            details = getattr(exc, "message_dict", None) or {"reminder": exc.messages}
            raise ValidationError(details) from exc
        return Response(_serialize(session), status=status.HTTP_201_CREATED)


class TimerStopView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=TimerStopRequestSerializer,
        parameters=[IF_MATCH_PARAMETER],
        responses={200: SessionResourceSerializer},
    )
    def post(self, request, session_id):
        session = _get_session(request.user, session_id)
        if session.end_time is not None:
            unsaved = _unsaved_stop_content(session, request.data)
            if unsaved:
                # Stopped elsewhere first: say so, rather than answer 200 and
                # quietly drop the note or reading this stop carried.
                return Response(
                    _envelope(
                        "already_stopped",
                        "This timer was already stopped elsewhere, so what this stop "
                        "carried wasn't saved.",
                        {"current": _serialize(session), "unsaved": unsaved},
                    ),
                    status=status.HTTP_409_CONFLICT,
                )
            return Response(_serialize(session), status=status.HTTP_200_OK)
        # One clock reading for the default end and the celebration's
        # before/after snapshots: a second read could land past a second
        # boundary, ending the session after the "after" instant and leaving
        # it uncounted.
        celebration_reference = timezone.now()
        before_progress = capture_timer_stop_progress(
            request.user, session, reference_instant=celebration_reference
        )
        # Parse (and validate the format of) If-Match here; the comparison
        # itself happens under the row lock inside the mutation service.
        expected_version = _parse_if_match(request)

        serializer = TimerStopRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        end_time = data.get(
            "end", celebration_reference.replace(microsecond=0)
        )
        _validate_not_future(end_time, "end")
        if end_time < session.start_time:
            raise ValidationError(
                {"end": ["End must be on or after the session start."]}
            )
        _check_session_reading(session.project, data.get("reading"))
        allocations = UNSET
        if "subproject_allocations" in data:
            allocations = _explicit_allocation_pairs(
                request.user, session.project, data["subproject_allocations"]
            )
        try:
            with transaction.atomic():
                session = SessionMutationService.mutate_session(
                    session.pk,
                    user=request.user,
                    end_time=end_time,
                    auto_stop_at=None,
                    note=data.get("note", UNSET),
                    allocations=allocations,
                    expected_version=expected_version,
                )
                _add_session_reading(session, data.get("reading"))
        except StaleVersionError as exc:
            return _version_conflict(exc.current)
        session.celebration = timer_stop_celebration(
            request.user,
            session,
            before_progress,
            # An explicit end may be (slightly) later than the reference.
            reference_instant=max(celebration_reference, session.end_time),
        )
        return Response(_serialize(session), status=status.HTTP_200_OK)


class TimerRestartView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=TimerRestartRequestSerializer,
        parameters=[IF_MATCH_PARAMETER],
        responses={200: SessionResourceSerializer},
    )
    def post(self, request, session_id):
        session = _get_session(request.user, session_id)
        expected_version = _parse_if_match(request)

        serializer = TimerRestartRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        restart_time = serializer.validated_data.get(
            "start", timezone.now().replace(microsecond=0)
        )
        _validate_not_future(restart_time, "start")
        auto_stop_duration = None
        if (
            session.auto_stop_at is not None
            and session.auto_stop_at > session.start_time
        ):
            auto_stop_duration = session.auto_stop_at - session.start_time
        try:
            session = SessionMutationService.mutate_session(
                session.pk,
                user=request.user,
                start_time=restart_time,
                end_time=None,
                auto_stop_at=(
                    restart_time + auto_stop_duration if auto_stop_duration else None
                ),
                expected_version=expected_version,
            )
        except StaleVersionError as exc:
            return _version_conflict(exc.current)
        return Response(_serialize(session), status=status.HTTP_200_OK)


class TimerDetailView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=TimerNoteRequestSerializer,
        parameters=[IF_MATCH_PARAMETER],
        responses={200: SessionResourceSerializer},
    )
    def patch(self, request, session_id):
        session = _get_session(request.user, session_id)
        if session.end_time is not None:
            return Response(
                _envelope(
                    "conflict",
                    f"Session {session_id} is completed; its timer note can no longer be changed.",
                ),
                status=status.HTTP_409_CONFLICT,
            )
        serializer = TimerNoteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        expected_version = _parse_if_match(request)
        try:
            session = SessionMutationService.mutate_session(
                session.pk,
                user=request.user,
                note=serializer.validated_data["note"] or None,
                expected_version=expected_version,
            )
        except StaleVersionError as exc:
            return _version_conflict(exc.current)
        return Response(_serialize(session), status=status.HTTP_200_OK)

    @extend_schema(
        request=None,
        parameters=[IF_MATCH_PARAMETER],
        responses={204: OpenApiResponse(description="Timer deleted.")},
    )
    def delete(self, request, session_id):
        session = _session_queryset(request.user).filter(pk=session_id).first()
        if session is None:
            return Response(status=status.HTTP_204_NO_CONTENT)
        if session.end_time is not None:
            return Response(
                _envelope(
                    "conflict",
                    f"Session {session_id} is completed; delete it via "
                    f"/api/v2/sessions/{session_id}.",
                ),
                status=status.HTTP_409_CONFLICT,
            )
        expected_version = _parse_if_match(request)
        try:
            SessionMutationService.delete_session(
                session.pk, user=request.user, expected_version=expected_version
            )
        except StaleVersionError as exc:
            return _version_conflict(exc.current)
        return Response(status=status.HTTP_204_NO_CONTENT)


class TimerRemindersView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses=TimerReminderListSerializer)
    def get(self, request, session_id):
        _get_session(request.user, session_id)
        reminders = list(
            TimerReminder.objects.filter(
                session_id=session_id,
                session__user=request.user,
                active=True,
            ).order_by("next_fire_at", "id")
        )
        return Response(
            TimerReminderListSerializer(
                {"count": len(reminders), "reminders": reminders}
            ).data
        )


class TimerReminderDetailView(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=None,
        responses={204: OpenApiResponse(description="Reminder cancelled.")},
    )
    def delete(self, request, session_id, reminder_id):
        with transaction.atomic():
            reminder = (
                TimerReminder.objects.select_for_update()
                .filter(
                    pk=reminder_id,
                    session_id=session_id,
                    session__user=request.user,
                    active=True,
                )
                .first()
            )
            if reminder is not None:
                reminder.active = False
                reminder.next_fire_at = None
                reminder.cancelled_at = timezone.now().replace(microsecond=0)
                reminder.save(
                    update_fields=["active", "next_fire_at", "cancelled_at"]
                )
        return Response(status=status.HTTP_204_NO_CONTENT)


