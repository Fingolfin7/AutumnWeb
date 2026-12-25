from datetime import date, datetime, time, timezone as dt_timezone

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from core.models import (
    Commitment,
    Context,
    NotificationEvent,
    Projects,
    ScheduledReminder,
    Tag,
)


class ProactiveNotificationModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "notifications", email="notifications@example.test", password="password"
        )
        self.other = User.objects.create_user(
            "other-notifications",
            email="other-notifications@example.test",
            password="password",
        )
        self.project = Projects.objects.create(user=self.user, name="Focused work")
        self.other_project = Projects.objects.create(user=self.other, name="Other work")
        self.fire_at = datetime(2026, 8, 30, 16, 30, tzinfo=dt_timezone.utc)

    def reminder(self, **overrides):
        values = {
            "user": self.user,
            "project": self.project,
            "cadence": "once",
            "timezone": "Europe/Prague",
            "anchor_date": date(2026, 8, 30),
            "anchor_time": time(18, 30),
            "next_fire_at": self.fire_at,
        }
        values.update(overrides)
        return ScheduledReminder(**values)

    def test_scheduled_reminder_target_is_exactly_one_of_project_context_or_tag(self):
        context = Context.objects.create(user=self.user, name="Exercise")
        tag = Tag.objects.create(user=self.user, name="Deep work")

        for targets in ({"context": context}, {"tag": tag}, {"project": None}):
            with self.subTest(targets=targets):
                invalid = self.reminder(**targets)
                with self.assertRaises(ValidationError):
                    invalid.full_clean()
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        invalid.save()

        by_context = self.reminder(project=None, context=context)
        by_context.save()
        by_context.full_clean()
        self.assertEqual(by_context.target_name, "Exercise")
        self.assertIn("Exercise", str(by_context))
        self.assertEqual(list(context.scheduled_reminders.all()), [by_context])

        by_tag = self.reminder(project=None, tag=tag)
        by_tag.save()
        by_tag.full_clean()
        self.assertEqual(by_tag.target_name, "Deep work")
        self.assertEqual(list(tag.scheduled_reminders.all()), [by_tag])

        foreign_context = Context.objects.create(user=self.other, name="Theirs")
        with self.assertRaises(ValidationError):
            self.reminder(project=None, context=foreign_context).full_clean()
        foreign_tag = Tag.objects.create(user=self.other, name="Theirs")
        with self.assertRaises(ValidationError):
            self.reminder(project=None, tag=foreign_tag).full_clean()

    def test_context_target_delete_cascades_reminder_and_cancels_pending_events(self):
        context = Context.objects.create(user=self.user, name="Exercise")
        reminder = self.reminder(project=None, context=context)
        reminder.save()
        event = NotificationEvent.objects.create(
            dedupe_key="scheduled-before-context-delete",
            event_type="scheduled_reminder",
            user=self.user,
            scheduled_reminder=reminder,
            payload={"title": "Scheduled"},
            scheduled_at=self.fire_at,
        )

        context.delete()

        self.assertFalse(ScheduledReminder.objects.filter(pk=reminder.pk).exists())
        event.refresh_from_db()
        self.assertEqual(event.status, "cancelled")
        self.assertIsNone(event.scheduled_reminder_id)

    def test_scheduled_reminder_clean_enforces_ownership_and_project_eligibility(self):
        with self.assertRaises(ValidationError):
            self.reminder(project=self.other_project).full_clean()

        paused = Projects.objects.create(user=self.user, name="Paused", status="paused")
        self.reminder(project=paused, cadence="daily").full_clean()

        archived = Projects.objects.create(user=self.user, name="Archived", status="archived")
        with self.assertRaises(ValidationError):
            self.reminder(project=archived, cadence="daily").full_clean()

    def test_commitment_queryset_delete_cancels_only_pending_source_events(self):
        context = Context.objects.create(user=self.user, name="Delete check")
        commitment = Commitment.objects.create(
            user=self.user,
            aggregation_type="context",
            context=context,
            commitment_type="sessions",
            target=1,
        )
        pending = NotificationEvent.objects.create(
            dedupe_key="commitment-before-delete",
            event_type="commitment_check",
            user=self.user,
            commitment=commitment,
            payload={"title": "Commitment"},
            scheduled_at=self.fire_at,
        )
        delivered = NotificationEvent.objects.create(
            dedupe_key="delivered-commitment-before-delete",
            event_type="commitment_check",
            user=self.user,
            commitment=commitment,
            payload={"title": "Already delivered"},
            scheduled_at=self.fire_at,
            status="delivered",
            delivered_at=self.fire_at,
        )

        Commitment.objects.filter(pk=commitment.pk).delete()

        pending.refresh_from_db()
        delivered.refresh_from_db()
        self.assertEqual(pending.status, "cancelled")
        self.assertEqual(delivered.status, "delivered")
        self.assertIsNone(pending.commitment_id)
        self.assertIsNone(delivered.commitment_id)
