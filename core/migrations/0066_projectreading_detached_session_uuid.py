from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0065_weekly_recap_model'),
    ]

    operations = [
        migrations.AddField(
            model_name='projectreading',
            name='detached_session_uuid',
            field=models.UUIDField(blank=True, null=True),
        ),
    ]
