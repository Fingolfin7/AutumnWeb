import json
from unittest import mock

from django.test import SimpleTestCase

from core.services.push import PushValidationError, _serialize_payload
from core.services.reminder_dispatcher import run_dispatch_pass


class NotificationPayloadTests(SimpleTestCase):
    def test_two_actions_are_bounded_and_keep_safe_relative_routes(self):
        payload = json.loads(
            _serialize_payload(
                {
                    "kind": "scheduled_reminder",
                    "identity": "schedule-4:2026-08-30T16:30:00+00:00",
                    "title": "Planned focus",
                    "body": "Start the session.",
                    "url": "/notifications/",
                    "actions": [
                        {
                            "action": "start",
                            "title": "Start timer",
                            "url": "/start_timer/?project_id=4",
                        },
                        {
                            "action": "snooze",
                            "title": "Snooze",
                            "url": "/notifications/schedules/4/snooze/",
                        },
                    ],
                }
            )
        )

        self.assertEqual(len(payload["actions"]), 2)
        self.assertEqual(payload["actions"][0]["title"], "Start timer")
        self.assertEqual(payload["actions"][1]["title"], "Snooze")
        self.assertEqual(payload["tag"], "autumn-scheduled_reminder-schedule-4:2026-08-30T16:30:00+00:00")

    def test_more_than_two_actions_and_unsafe_paths_are_rejected(self):
        base = {"title": "A", "body": "B", "url": "/notifications/"}
        for unsafe in (
            {"actions": [{"action": f"a{n}", "title": "A", "url": "/timers/"} for n in range(3)]},
            {"url": "https://attacker.invalid/"},
            {"actions": [{"action": "open", "title": "Open", "url": "/admin/"}]},
            {"actions": [{"action": "open", "title": "Open", "url": "/notifications/../admin/"}]},
            {
                "actions": [
                    {"action": "open", "title": "One", "url": "/timers/"},
                    {"action": "open", "title": "Two", "url": "/timers/"},
                ]
            },
        ):
            with self.subTest(unsafe), self.assertRaises(PushValidationError):
                _serialize_payload({**base, **unsafe})


class DispatcherProactiveContractTests(SimpleTestCase):
    def test_timer_backlog_leaves_no_budget_for_proactive_claims(self):
        with mock.patch(
            "core.services.proactive_notifications.claim_due_proactive_notifications"
        ) as proactive_claim, mock.patch(
            "core.utils.stop_expired_timers", return_value=[]
        ), mock.patch(
            "core.services.reminders.claim_due_reminders", return_value=["timer"]
        ), mock.patch(
            "core.services.push.flush_outbox", return_value=0
        ), mock.patch(
            "core.services.weekly_email.send_due_weekly_emails", return_value=0
        ):
            self.assertEqual(run_dispatch_pass(limit=1), (0, ["timer"], 0))
        proactive_claim.assert_not_called()
