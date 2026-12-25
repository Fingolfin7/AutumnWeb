"""Preview or send the weekly review email for one account."""

from datetime import date, datetime, timedelta

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from core.services.proactive_notifications import (
    ensure_notification_preferences, local_wall_to_utc, weekly_review_window,
)
from core.services.weekly_email import build_weekly_digest, render_weekly_email
from core.utils import user_timezone


class Command(BaseCommand):
    help = "Render (and optionally send) the weekly review email for one account."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--week", type=date.fromisoformat, help="First day of the week (default: the last 7 days).")
        parser.add_argument("--no-ai", action="store_true", help="Quote notes instead of the AI recap.")
        parser.add_argument("--html", help="Write the HTML version to this path.")
        parser.add_argument("--send", action="store_true", help="Email it to the account's address.")

    def handle(self, username, week, no_ai, html, send, **options):
        user = User.objects.filter(username=username).first()
        if user is None:
            raise CommandError(f"No user {username!r}.")
        preference = ensure_notification_preferences(user)
        zone = user_timezone(user)
        slot = datetime.combine(
            (week or (datetime.now(zone).date() - timedelta(days=7))) + timedelta(days=7),
            preference.weekly_review_time,
        )
        start, end, zone = weekly_review_window(preference, local_wall_to_utc(slot, zone.key, strict=False))
        digest = build_weekly_digest(user, start, end, zone, use_ai=not no_ai)
        if digest is None:
            self.stdout.write("Nothing to say for that week; no email would be sent.")
            return
        message = render_weekly_email(user, digest)
        self.stdout.write(f"Subject: {message.subject}\n\n{message.body}")
        if html:
            with open(html, "w", encoding="utf-8") as handle:
                handle.write(message.alternatives[0].content)
        if send:
            message.send()
            self.stdout.write(self.style.SUCCESS(f"Sent to {user.email}."))
