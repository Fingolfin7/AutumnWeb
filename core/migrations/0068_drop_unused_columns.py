from django.db import migrations, models


class Migration(migrations.Migration):
    """Drop the columns 0067 stopped using, now that no release reads them.

    0067 took them out of Django's state only, so they go back into the state
    before the real removal."""

    dependencies = [("core", "0067_forget_unused_columns")]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddField("notificationevent", "attempts", models.PositiveIntegerField(default=0, db_default=0)),
                migrations.AddField("notificationevent", "next_attempt_at", models.DateTimeField(null=True, blank=True)),
                migrations.AddField("notificationevent", "lease_until", models.DateTimeField(null=True, blank=True)),
                migrations.AddField("pushsubscription", "expiration_time", models.DateTimeField(null=True, blank=True)),
                migrations.AddField("pushsubscription", "disabled_at", models.DateTimeField(null=True, blank=True)),
                migrations.AddField("pushsubscription", "last_error", models.TextField(blank=True, default="", db_default="")),
                migrations.AddField("scheduledreminder", "last_snoozed_at", models.DateTimeField(null=True, blank=True)),
                migrations.AddField("mcpgrant", "token_digest", models.CharField(max_length=64, unique=True, null=True, blank=True)),
                migrations.AddIndex("notificationevent", models.Index(fields=["status", "next_attempt_at", "id"], name="notifyevent_due_idx")),
            ]
        ),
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
