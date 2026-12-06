"""The weekly review email: what it says, how it reaches the model, and its delivery."""

from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase

from core.models import NotificationEvent, NotificationPreference, Projects, Sessions
from core.services.weekly_email import build_weekly_digest, send_due_weekly_emails

ZONE = ZoneInfo("Europe/Prague")
START = datetime(2026, 11, 23, tzinfo=ZONE)  # A Monday.
END = START + timedelta(days=7)
NOW = END + timedelta(hours=9)


class WeeklyEmailTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("finrod", "finrod@example.com", "pw")
        self.thesis = Projects.objects.create(user=self.user, name="Thesis", start_date=START - timedelta(days=90))
        self.guitar = Projects.objects.create(user=self.user, name="Guitar", start_date=START - timedelta(days=90))
        Projects.objects.create(user=self.user, name="Pottery", start_date=START - timedelta(days=90))
        for week in range(1, 5):  # The usual: 2h thesis and 2h guitar a week.
            self.session(self.thesis, START - timedelta(weeks=week), 120)
            self.session(self.guitar, START - timedelta(weeks=week, hours=-3), 120)
        self.session(self.thesis, START + timedelta(days=1), 300, "Outlined chapter two.")
        self.session(self.thesis, START + timedelta(days=3), 180,
                     "Rewrote the intro. Still need to email the supervisor about the survey.")

    def session(self, project, start, minutes, note=""):
        return Sessions.objects.create(user=self.user, project=project, start_time=start,
                                       end_time=start + timedelta(minutes=minutes), note=note)

    def test_the_digest_says_what_changed_and_where_you_left_off(self):
        digest = build_weekly_digest(self.user, START, END, ZONE, now=NOW, use_ai=False)
        self.assertEqual(digest["total"], "8h")
        self.assertEqual(digest["changes"], [
            "Thesis took 8h, 4× its usual 2h",
            "Guitar got nothing this week (usually 2h)",
        ])
        self.assertEqual(digest["left_off"], [{
            "project": "Thesis", "when": "Thursday",
            "text": "Rewrote the intro. Still need to email the supervisor about the survey.",
        }])
        self.assertEqual(digest["quiet"], ["Pottery"])
        self.assertIsNone(build_weekly_digest(self.user, END + timedelta(weeks=8), END + timedelta(weeks=9),
                                              ZONE, now=NOW, use_ai=False))

    def test_the_recap_tries_the_chatgpt_login_before_the_api_key(self):
        self.user.profile.ai_features_enabled = True
        self.user.profile.save()
        NotificationPreference.objects.create(user=self.user, weekly_recap_model="gpt-6.1-sol", weekly_recap_effort="high")
        recap = {"week": "Mostly the thesis.", "projects": [
            {"project": "Thesis", "recap": "You rewrote the intro.", "open_threads": ["Email the supervisor"]}]}
        routes = []

        def answer(credential, route, entries, schema, projects, model, effort):
            routes.append((route, credential, model, effort))
            if route == "oauth":
                raise RuntimeError("usage limit")
            return recap

        with patch("users.codex_auth.get_profile_access_token", return_value="chatgpt-token"), \
                patch("users.models.Profile.get_api_key", return_value="sk-test"), \
                patch("core.services.weekly_email._recap_once", side_effect=answer):
            digest = build_weekly_digest(self.user, START, END, ZONE, now=NOW)
        self.assertEqual(routes, [("oauth", "chatgpt-token", "gpt-6.1-sol", "high"),
                                  ("api_key", "sk-test", "gpt-6.1-sol", "high")])
        self.assertEqual(digest["recap"], recap)
        self.assertEqual(digest["left_off"], [])
        self.assertEqual(
            list(self.user.recommendationusage_set.values_list("provider", "auth_route", "success")),
            [("weekly-email", "oauth", False), ("weekly-email", "api_key", True)],
        )

    def test_the_dispatcher_sends_it_once_and_retries_a_failure(self):
        NotificationPreference.objects.create(user=self.user, weekly_review_enabled=True, weekly_review_email=True)
        event = NotificationEvent.objects.create(
            dedupe_key="weekly-review:test", event_type="weekly_review", user=self.user,
            scheduled_at=END + timedelta(hours=9), email_due_at=END + timedelta(hours=9),
        )
        with patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("smtp down")):
            self.assertEqual(send_due_weekly_emails(now=NOW), 0)
        event.refresh_from_db()
        self.assertEqual((event.email_attempts, event.email_due_at), (1, NOW + timedelta(minutes=30)))

        later = NOW + timedelta(hours=1)
        self.assertEqual(send_due_weekly_emails(now=later), 1)
        self.assertEqual(send_due_weekly_emails(now=later), 0)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Your Autumn week: 8h")
        self.assertIn("Still need to email the supervisor", mail.outbox[0].body)
