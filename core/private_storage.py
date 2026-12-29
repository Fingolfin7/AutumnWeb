from uuid import uuid4

from django.conf import settings
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateLocal(FileSystemStorage):
    @property
    def location(self):
        return str(settings.PRIVATE_MEDIA_ROOT)

    def url(self, name):
        raise ValueError("Use the authenticated media endpoint.")


class UnconfiguredStorage(Storage):
    """Existing S3 installations can run with all media writes disabled."""

    def _open(self, *args, **kwargs):
        raise OSError("Private media storage is not configured.")

    _save = exists = delete = _open


def private_storage():
    if settings.USE_S3:
        from storages.backends.s3 import S3Storage
        if not settings.SESSION_MEDIA_BUCKET:
            return UnconfiguredStorage()
        return S3Storage(bucket_name=settings.SESSION_MEDIA_BUCKET, custom_domain=None,
                         querystring_auth=True, default_acl=None, file_overwrite=False)
    return PrivateLocal(file_permissions_mode=0o600, directory_permissions_mode=0o700)


def private_path(instance, filename):
    return f"session-media/{instance.user_id}/{uuid4().hex}"
