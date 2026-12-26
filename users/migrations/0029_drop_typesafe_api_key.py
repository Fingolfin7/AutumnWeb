from django.db import migrations, models


class Migration(migrations.Migration):
    """Drop the column 0028 stopped using, now that no release reads it. It goes
    back into Django's state first, since 0028 took it out of there."""

    dependencies = [("users", "0028_forget_typesafe_api_key")]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddField("profile", "typesafe_api_key_enc", models.BinaryField(null=True, blank=True, editable=False)),
            ]
        ),
        migrations.RemoveField("profile", "typesafe_api_key_enc"),
    ]
