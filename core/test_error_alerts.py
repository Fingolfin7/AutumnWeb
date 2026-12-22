import logging
import sys
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings

from core.error_alerts import DAILY_LIMIT, REPEAT_AFTER, ErrorAlertHandler, send_alert


class ErrorAlertTests(TestCase):
    def setUp(self):
        self.handler = ErrorAlertHandler()

    def record(self, msg="Broke: %s", *args, name="main", exc=None, **extra):
        info = None
        if exc:
            try:
                raise exc
            except Exception:
                info = sys.exc_info()
        return logging.getLogger(name).makeRecord(name, logging.ERROR, __file__, 1, msg, args, info, extra=extra)

    def test_one_email_per_kind_of_error_a_day(self):
        send = self.handler._message
        subject, body = send(self.record(exc=ValueError("first")), 0)
        self.assertEqual(subject, "Autumn error: ValueError in test_error_alerts.py:record")
        self.assertIn("ValueError: first", body)
        self.assertIsNone(send(self.record(exc=ValueError("second")), 60))
        self.assertIsNotNone(send(self.record(exc=KeyError("other")), 60))
        _, body = send(self.record(exc=ValueError("third")), REPEAT_AFTER + 61)
        self.assertIn("1 more time(s)", body)

    def test_browser_reports_cannot_use_up_the_server_budget(self):
        for n in range(DAILY_LIMIT["browser"] + 5):
            self.handler._message(self.record(alert_source="browser", alert_key=str(n)), n)
        self.assertIsNone(self.handler._message(self.record(alert_source="browser", alert_key="x"), 50))
        self.assertIsNotNone(self.handler._message(self.record(exc=ValueError("server")), 50))

    def test_probing_is_ignored(self):
        with patch("core.error_alerts.threading.Thread") as thread:
            self.handler.handle(self.record(name="django.security.DisallowedHost"))
            thread.assert_not_called()
            self.handler.handle(self.record())
            thread.assert_called_once()

    def test_goes_to_superusers_unless_addresses_are_set(self):
        User.objects.create_superuser("owner", "owner@example.com", "pw")
        User.objects.create_user("guest", "guest@example.com", "pw")
        send_alert("Subject", "Body")
        with override_settings(ERROR_ALERT_EMAILS=["ops@example.com"]):
            send_alert("Subject", "Body")
        self.assertEqual([m.to for m in mail.outbox], [["owner@example.com"], ["ops@example.com"]])

    def test_a_failed_alert_only_warns(self):
        with override_settings(ERROR_ALERT_EMAILS=["ops@example.com"]), patch(
            "django.core.mail.send_mail", side_effect=OSError("down")
        ), self.assertLogs("main", "WARNING") as logs:
            send_alert("Subject", "Body")
        self.assertEqual([r.levelname for r in logs.records], ["WARNING"])

    def test_page_crash_is_logged_for_the_owner(self):
        self.client.force_login(User.objects.create_user("guest", "guest@example.com", "pw"))
        with self.assertLogs("core.client", "ERROR") as logs:
            response = self.client.post(
                "/api/v2/client-errors/",
                {"message": "TypeError: x is undefined", "path": "/charts/", "stack": "at Chart"},
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(logs.records[0].alert_source, "browser")
