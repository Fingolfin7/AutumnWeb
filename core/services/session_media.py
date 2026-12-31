"""One content policy for browser uploads, API clients and account restore."""
import io
import struct
from dataclasses import dataclass

from PIL import Image

from core.models import MediaAccess, SessionMedia
from django.db.models import Sum
from django.conf import settings

MAX_BYTES = 8 * 1024**2
ACCOUNT_BYTES = 128 * 1024**2
SESSION_COUNT = 8


@dataclass(frozen=True)
class MediaPermissions:
    images: bool
    audio: bool
    transcription: bool
    storage_unavailable: bool


def access(user, lock=False):
    rows = MediaAccess.objects
    if lock:
        rows = rows.select_for_update()
    flags = rows.filter(user=user).first() or MediaAccess(user=user)
    unavailable = settings.USE_S3 and not settings.SESSION_MEDIA_BUCKET
    return MediaPermissions(
        images=flags.images and not unavailable,
        audio=flags.audio and not unavailable,
        transcription=flags.transcription,
        storage_unavailable=unavailable and (flags.images or flags.audio),
    )


def used_bytes(user):
    return SessionMedia.objects.filter(user=user).aggregate(total=Sum("size"))["total"] or 0


def inspect_media(data):
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("Choose a nonempty file up to 8 MiB.")
    # Only canonical PCM WAV. Count samples, never trust container duration.
    if data.startswith(b"RIFF") and len(data) > 44:
        _, length, fmt, chunk, codec, channels, hz, rate, stride, bits, tag, size = struct.unpack(
            "<4sI8sIHHIIHH4sI", data[:44])
        if (length == len(data) - 8 and fmt == b"WAVEfmt " and chunk == 16 and codec == 1
                and channels in (1, 2) and 8000 <= hz <= 48000 and rate == hz * stride
                and stride == channels * 2 and bits == 16 and tag == b"data"
                and size == len(data) - 44 and size % stride == 0 and size <= 120 * rate):
            return "audio/wav", (1000 * size + rate - 1) // rate
        raise ValueError("Use 16-bit PCM WAV up to two minutes.")
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 20_000_000 or getattr(image, "is_animated", False):
                raise ValueError()
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            return Image.MIME[image.format], 0
    except Exception as exc:
        raise ValueError("Choose a still JPEG, PNG or WebP up to 20 megapixels, or PCM WAV.") from exc
