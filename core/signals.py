"""Core signal registrations.

Session totals deliberately do not use model signals. A scalar save and the
following many-to-many update are separate events, so no signal sees a complete
before/after edit. Normal mutations use core.services instead.
"""

from django.db.models.signals import (
    m2m_changed,
    post_delete,
    post_save,
    pre_delete,
)
from django.dispatch import receiver
from django.utils import timezone

from core.models import (
    Commitment,
    NotificationDelivery,
    NotificationEvent,
    NotificationPreference,
    ProjectReading,
    Projects,
    ScheduledReminder,
    Sessions,
    SubProjects,
    TimerReminder,
)
from users.models import Profile


def _wake_reminder_dispatcher_after_commit(sender, update_fields=None, **kwargs):
    # Editing a running timer's note changes neither its auto-stop deadline
    # nor any reminder deadline. Avoid waking the dispatcher for that common
    # save while keeping full saves and all deadline changes observable.
    if sender is Sessions and update_fields is not None and set(update_fields) <= {
        "note", "version"
    }:
        return
    # Import lazily: signals are loaded from CoreConfig.ready(), which also
    # owns dispatcher startup and must remain safe during app initialization.
    from core.services.reminder_dispatcher import wake_dispatcher_on_commit

    wake_dispatcher_on_commit()


for _deadline_model in (
    Sessions,
    TimerReminder,
    ScheduledReminder,
    NotificationPreference,
    NotificationEvent,
    NotificationDelivery,
):
    post_save.connect(
        _wake_reminder_dispatcher_after_commit,
        sender=_deadline_model,
        dispatch_uid=(
            f"wake_reminder_dispatcher_save_{_deadline_model._meta.label_lower}"
        ),
    )
    post_delete.connect(
        _wake_reminder_dispatcher_after_commit,
        sender=_deadline_model,
        dispatch_uid=(
            f"wake_reminder_dispatcher_delete_{_deadline_model._meta.label_lower}"
        ),
    )


@receiver(m2m_changed, sender=Projects.tags.through)
def mark_commitments_dirty_for_project_tag_change(sender, instance, action, **kwargs):
    if action in {"post_add", "post_remove", "post_clear"}:
        Commitment.objects.filter(user_id=instance.user_id).update(
            needs_recompute=True
        )


def _cancel_pending_source_events(**source):
    """Make a disappearing notification source inert before its FK is nulled.

    The event foreign keys intentionally use ``SET_NULL`` so delivery history
    survives source deletion.  A pre-delete hook is therefore the lifecycle
    boundary that prevents a queued event from becoming a stale push.  Signals
    cover instance deletes, queryset deletes, and cascades from target objects.
    """

    NotificationEvent.objects.filter(status="pending", **source).update(
        status="cancelled",
        completed_at=timezone.now(),
        next_attempt_at=None,
        lease_until=None,
    )


@receiver(pre_delete, sender=ScheduledReminder)
def cancel_scheduled_reminder_events_before_delete(sender, instance, **kwargs):
    _cancel_pending_source_events(scheduled_reminder_id=instance.pk)


@receiver(pre_delete, sender=Commitment)
def cancel_commitment_events_before_delete(sender, instance, **kwargs):
    _cancel_pending_source_events(commitment_id=instance.pk)


@receiver(pre_delete, sender=Sessions)
def remember_reading_sessions_before_delete(sender, instance, **kwargs):
    """A deleted session's readings stay on the project (SET_NULL); remember
    which session they came with, so re-recording it relinks them."""
    if instance.uuid:
        ProjectReading.objects.filter(session_id=instance.pk).update(
            detached_session_uuid=instance.uuid
        )


# Search vectors: any edit that can change a record's embedded text queues a
# background re-embed of the account (core.services.embedding_sync), which
# finds the stale vectors by digest. Running timers aren't embedded yet, and
# deleting a session or project just cascades its vector away.
def _request_embedding_sync(sender, instance, **kwargs):
    if sender is Sessions and instance.end_time is None:
        return
    from core.services.embedding_sync import request_sync_on_commit

    request_sync_on_commit(instance.user_id)


for _embedded_model in (Sessions, Projects, SubProjects):
    post_save.connect(
        _request_embedding_sync,
        sender=_embedded_model,
        dispatch_uid=f"request_embedding_sync_save_{_embedded_model._meta.label_lower}",
    )
# A deleted subproject drops its name from its sessions' and project's text.
post_delete.connect(
    _request_embedding_sync,
    sender=SubProjects,
    dispatch_uid="request_embedding_sync_delete_core.subprojects",
)


@receiver(post_save, sender=Profile)
def request_embedding_sync_for_profile(sender, instance, **kwargs):
    # Turning AI features on or saving an OpenAI key embeds the account
    # without waiting for its next edit.
    if instance.ai_features_enabled and instance.openai_api_key_enc:
        from core.services.embedding_sync import request_sync_on_commit

        request_sync_on_commit(instance.user_id)
