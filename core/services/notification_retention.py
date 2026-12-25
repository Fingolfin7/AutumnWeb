from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from core.models import NotificationEvent


TERMINAL_EVENT_STATUSES = ("delivered", "unavailable", "failed", "cancelled")
MAX_CLEANUP_BATCH_SIZE = 1000


def cleanup_notification_history(*, now=None, retention_days=None, batch_size=None, dry_run=False):
    """Delete a bounded batch of old terminal events.

    Nothing is sent for a finished event, so a delivery still pending on one
    (left behind when a reminder is cancelled) goes with it.
    """
    now = now or timezone.now()
    if retention_days is None:
        retention_days = settings.NOTIFICATION_HISTORY_RETENTION_DAYS
    if batch_size is None:
        batch_size = settings.NOTIFICATION_HISTORY_CLEANUP_BATCH_SIZE
    batch_size = min(MAX_CLEANUP_BATCH_SIZE, max(1, batch_size))
    if retention_days <= 0:
        return 0

    cutoff = now - timedelta(days=retention_days)
    candidates = NotificationEvent.objects.filter(
        status__in=TERMINAL_EVENT_STATUSES,
        completed_at__lt=cutoff,
    ).order_by("completed_at", "pk")[:batch_size]
    candidate_ids = list(candidates.values_list("pk", flat=True))
    if dry_run:
        return len(candidate_ids)

    _, deleted = NotificationEvent.objects.filter(pk__in=candidate_ids).delete()
    return deleted.get("core.NotificationEvent", 0)
