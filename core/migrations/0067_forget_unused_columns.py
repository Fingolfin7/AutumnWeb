from django.db import migrations


class Migration(migrations.Migration):
    """Stop using columns nothing reads. The database keeps them for now, so
    the previous release keeps working while this one deploys."""

    dependencies = [("core", "0066_projectreading_detached_session_uuid")]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveIndex("notificationevent", "notifyevent_due_idx"),
                migrations.RemoveField("notificationevent", "attempts"),
                migrations.RemoveField("notificationevent", "next_attempt_at"),
                migrations.RemoveField("notificationevent", "lease_until"),
                migrations.RemoveField("pushsubscription", "expiration_time"),
                migrations.RemoveField("pushsubscription", "disabled_at"),
                migrations.RemoveField("pushsubscription", "last_error"),
                migrations.RemoveField("scheduledreminder", "last_snoozed_at"),
                migrations.RemoveField("mcpgrant", "token_digest"),
            ]
        )
    ]
