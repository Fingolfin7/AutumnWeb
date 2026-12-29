from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from datetime import timedelta

from core.models import MediaAccess, SessionMedia


class Command(BaseCommand):
    help = "Set account permissions for session files or purge expired undo files."

    def add_arguments(self, parser):
        parser.add_argument("username", nargs="?")
        parser.add_argument("--purge-detached", action="store_true")
        for field in ("images", "audio", "transcription"):
            parser.add_argument("--" + field, choices=["on", "off"])

    @transaction.atomic
    def handle(self, username, purge_detached, **options):
        if purge_detached:
            rows = SessionMedia.objects.filter(session=None, detached_at__lt=timezone.now() - timedelta(days=1))
            if username:
                rows = rows.filter(user__username=username)
            self.stdout.write(str(rows.delete()[0]))
            return
        try:
            user = User.objects.select_for_update().get(username=username)
        except User.DoesNotExist:
            raise CommandError("Supply an existing username.")
        changes = {key: options[key] == "on" for key in ("images", "audio", "transcription") if options[key]}
        flags, _ = MediaAccess.objects.update_or_create(user=user, defaults=changes)
        self.stdout.write(f"images={flags.images} audio={flags.audio} transcription={flags.transcription}")
