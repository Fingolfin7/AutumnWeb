from django.db import migrations


class Migration(migrations.Migration):
    """Stop using a column nothing reads. The database keeps it for now, so the
    previous release keeps working while this one deploys."""

    dependencies = [("users", "0027_profile_awaiting_email_confirmation")]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[migrations.RemoveField("profile", "typesafe_api_key_enc")]
        )
    ]
