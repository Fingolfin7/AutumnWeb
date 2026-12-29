"""Private session originals. Only an explicit transcription action calls OpenAI."""
import base64
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema, extend_schema_field, OpenApiTypes
from PIL import Image, ImageOps
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.models import Sessions, SessionMedia, TranscriptionAttempt
from core.services import session_media as policy
from core.services.backup_archive import clean_rollback_files
from .exceptions import V2APIView


@extend_schema_field(OpenApiTypes.BINARY)
class OriginalFileField(serializers.FileField):
    pass


class SessionMediaUploadSerializer(serializers.Serializer):
    request_id = serializers.UUIDField()
    file = OriginalFileField(help_text="Still JPEG, PNG, WebP or 16-bit PCM WAV, at most 8 MiB and 120 seconds.")
    caption = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")
    mode = serializers.ChoiceField(choices=["store", "both", "text"], default="store")


class OriginalSerializer(serializers.Serializer):
    mime = serializers.CharField()
    base64 = serializers.CharField()


class TranscriptSerializer(serializers.Serializer):
    keep_audio = serializers.BooleanField(default=True)


class ReceiptSerializer(serializers.Serializer):
    saved = serializers.BooleanField()


def owned(user, pk):
    return get_object_or_404(SessionMedia, pk=pk, user=user, session__user=user)


def transcribe(user, session_id, job, raw, duration, item=None, keep=True):
    profile = user.profile
    if not policy.access(user).transcription or not profile.ai_features_enabled:
        raise PermissionDenied("Transcription is disabled.")
    key = profile.get_api_key("openai")
    if not key:
        raise ValidationError("Configure your OpenAI API key in Settings.")
    attempts = TranscriptionAttempt.objects.filter(user=user, job=job)
    # Worker death must not block an explicit retry permanently. A late
    # provider response cannot append after its reservation has expired.
    attempts.filter(status="pending", created_at__lt=timezone.now() - timedelta(minutes=10)).update(status="failed")
    if attempts.filter(status="done").exists():
        return
    try:
        with transaction.atomic():
            attempt = TranscriptionAttempt.objects.create(user=user, job=job, duration_ms=duration)
    except IntegrityError:
        raise ValidationError("Transcription already requested. Refresh to check the note.")
    try:
        from openai import OpenAI
        with OpenAI(api_key=key, max_retries=0, timeout=60) as client:
            response = client.audio.transcriptions.create(
                file=("note.wav", raw, "audio/wav"), model="gpt-transcribe")
        attempt.estimated_usd = Decimal(duration) * Decimal("0.0045") / 60000
        text = response.text.strip()
        if not text or "\0" in text:
            raise ValueError()
    except Exception:
        attempts.filter(pk=attempt.pk).update(status="failed", estimated_usd=attempt.estimated_usd)
        raise ValidationError("Transcription failed. Keep the recording and retry.") from None
    try:
        with transaction.atomic():
            if not attempts.select_for_update().filter(pk=attempt.pk, status="pending").exists():
                raise ValueError("Expired reservation")
            session = Sessions.objects.select_for_update().get(user=user, pk=session_id)
            session.note = "\n\n".join(filter(None, [session.note, text]))
            session.version += 1
            session.save(update_fields=["version", "note"])
            if item:
                rows = SessionMedia.objects.filter(pk=item.pk, user=user, session=session)
                if keep:
                    rows.update(transcribed=True)
                else:
                    rows.delete()
            attempt.status = "done"
            attempt.save()
    except Exception:
        attempts.filter(pk=attempt.pk).update(status="unsaved", estimated_usd=attempt.estimated_usd)
        raise ValidationError("Could not save transcript. Check the session before retrying.") from None


class MediaUpload(V2APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser]

    @extend_schema(operation_id="session_media_upload", request=SessionMediaUploadSerializer, responses=ReceiptSerializer)
    def post(self, request, session_uuid):
        """Attach to a completed session. Reuse request_id only for the same file.
        Modes both and text explicitly send the clip to OpenAI using the account key.
        Text mode appends the transcript without retaining the audio."""
        form = SessionMediaUploadSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        user = request.user
        session = get_object_or_404(Sessions, user=user, uuid=session_uuid, end_time__isnull=False)
        mode, job = data["mode"], data["request_id"]
        raw = data["file"].read(policy.MAX_BYTES + 1)
        try:
            mime, duration = policy.inspect_media(raw)
        except ValueError as exc:
            raise ValidationError(str(exc))
        item = None
        if mode != "store" and not duration:
            raise ValidationError("Only audio can be transcribed.")
        if mode != "store" and not policy.access(user).transcription:
            raise PermissionDenied()
        if mode == "text":
            # A previous keep-both attempt may have stored the original before
            # transcription failed. Remove only that exact clip after success.
            item = SessionMedia.objects.filter(user=user, request_id=job).first()
            if item:
                with item.file.open() as source:
                    if item.session_id != session.pk or source.read() != raw:
                        raise ValidationError("This upload ID has already been used.")
        else:
            rollback = []
            try:
                with transaction.atomic():
                    User.objects.select_for_update().get(pk=user.pk)
                    session = get_object_or_404(Sessions.objects.select_for_update(), user=user, pk=session.pk)
                    flags = policy.access(user, lock=True)
                    if not (flags.audio if duration else flags.images):
                        raise PermissionDenied()
                    item = SessionMedia.objects.filter(user=user, request_id=job).first()
                    if item:
                        with item.file.open() as source:
                            same = item.session_id == session.pk and source.read() == raw
                        if not same:
                            raise ValidationError("This upload ID has already been used.")
                    else:
                        if (session.media.count() >= policy.SESSION_COUNT or
                                policy.used_bytes(user) + len(raw) > policy.ACCOUNT_BYTES):
                            raise ValidationError("Session or account attachment limit reached.")
                        item = SessionMedia(user=user, session=session, request_id=job, mime=mime,
                                            duration_ms=duration, caption=data["caption"], size=len(raw))
                        item.file.save("original", ContentFile(raw), save=False)
                        rollback.append((item.file.storage, item.file.name))
                        item.save()
            except Exception:
                clean_rollback_files(rollback)
                raise
        if mode != "store" and not (item and item.transcribed):
            transcribe(user, session.pk, job, raw, duration, item, keep=mode == "both")
        return Response({"saved": True})


class MediaDetail(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="session_media_retrieve", responses=OriginalSerializer)
    def get(self, request, media_id):
        """Explicitly retrieve one private original as base64."""
        item = owned(request.user, media_id)
        with item.file.open() as source:
            return Response({"mime": item.mime, "base64": base64.b64encode(source.read()).decode()},
                            headers={"Cache-Control": "private, no-store"})

    @extend_schema(operation_id="session_media_destroy", responses={204: None})
    def delete(self, request, media_id):
        owned(request.user, media_id).delete()
        return Response(status=204)

    @extend_schema(operation_id="session_media_transcribe", request=TranscriptSerializer, responses=ReceiptSerializer)
    def post(self, request, media_id):
        """Send this saved clip to OpenAI and append the transcript. With keep_audio=false delete only on success."""
        item = owned(request.user, media_id)
        form = TranscriptSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        if not item.duration_ms:
            raise ValidationError("Select an audio clip.")
        if not item.transcribed:
            with item.file.open() as source:
                raw = source.read(policy.MAX_BYTES + 1)
            try:
                metadata = policy.inspect_media(raw)
            except ValueError as exc:
                raise ValidationError(str(exc))
            if metadata != (item.mime, item.duration_ms):
                raise ValidationError("The clip has changed.")
            transcribe(request.user, item.session_id, item.request_id, raw, item.duration_ms,
                       item, form.validated_data["keep_audio"])
        return Response({"saved": True})


class MediaFile(V2APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="session_media_file", responses=OpenApiTypes.BINARY)
    def get(self, request, media_id):
        item = owned(request.user, media_id)
        with item.file.open() as source:
            raw = source.read()
        if request.GET.get("thumb") and not item.duration_ms:
            with Image.open(BytesIO(raw)) as image:
                image.thumbnail((360, 360))
                buffer = BytesIO()
                ImageOps.exif_transpose(image).convert("RGB").save(buffer, "JPEG")
                raw, item.mime = buffer.getvalue(), "image/jpeg"
        return HttpResponse(raw, content_type=item.mime, headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        })
