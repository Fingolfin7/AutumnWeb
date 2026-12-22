"""What the Home page shows, read through GET /api/v2/dashboard/ and /reports/timeline/.

These cases came from the server-rendered dashboard's tests (core.tests
DashboardViewTests and core.test_dashboard_desk): the React Home page renders
this payload and nothing else.
"""

from datetime import datetime, timedelta, timezone as datetime_timezone
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from freezegun import freeze_time

from core.models import Commitment, Context, ProjectReading, Projects, Sessions, SubProjects


class DashboardApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="finrod", password="pw")
        self.context = Context.objects.create(user=self.user, name="Work")
        self.atlas = Projects.objects.create(user=self.user, name="Atlas API", context=self.context)
        self.autumn = Projects.objects.create(user=self.user, name="Autumn", context=self.context)
        self.client.force_login(self.user)

    def _session(self, project, minutes_ago, length=30, subs=()):
        end = timezone.now() - timedelta(minutes=minutes_ago)
        session = Sessions.objects.create(
            user=self.user,
            project=project,
            start_time=end - timedelta(minutes=length),
            end_time=end,
        )
        for name in subs:
            sub, _ = SubProjects.objects.get_or_create(
                user=self.user, parent_project=project, name=name
            )
            session.subprojects.add(sub)
        return session

    def _timer(self, project, subs=()):
        timer = Sessions.objects.create(
            user=self.user, project=project, start_time=timezone.now() - timedelta(minutes=10)
        )
        for name in subs:
            sub, _ = SubProjects.objects.get_or_create(
                user=self.user, parent_project=project, name=name
            )
            timer.subprojects.add(sub)
        return timer

    def _dashboard(self, **params):
        response = self.client.get("/api/v2/dashboard/", params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()


    def test_active_timers_are_counted_and_listed(self):
        timer = self._timer(self.atlas, subs=["auth"])
        payload = self._dashboard()
        self.assertEqual(payload["active_timers_count"], 1)
        self.assertEqual([row["id"] for row in payload["active_timers"]], [timer.pk])

    def test_timer_count_can_exceed_the_five_visible_timers(self):
        for i in range(7):
            self._timer(Projects.objects.create(user=self.user, name=f"Project {i}"))
        payload = self._dashboard()
        self.assertEqual(payload["active_timers_count"], 7)
        self.assertEqual(len(payload["active_timers"]), 5)

    @freeze_time("2026-09-20 12:00:00+00:00")
    def test_busy_day_does_not_add_queries_per_session(self):
        first = self._session(self.atlas, 10, subs=["auth"])
        ProjectReading.objects.create(
            project=self.atlas, session=first, recorded_at=first.end_time, value=42
        )
        self._timer(self.autumn, subs=["ui"])
        self._dashboard()
        with CaptureQueriesContext(connection) as single:
            self._dashboard()
        count = len(single)
        for offset in range(20, 140, 10):
            self._session(self.atlas, offset, subs=["auth"])
        with self.assertNumQueries(count):
            payload = self._dashboard()
        rows = payload["recent_sessions"][0]["sessions"]
        self.assertEqual(len(rows), 13)
        self.assertEqual(rows[0]["reading"]["value"], 42)
        self.assertEqual(rows[-1]["subproject_allocations"][0]["name"], "auth")
        self.assertEqual(payload["active_timers"][0]["subproject_allocations"][0]["name"], "ui")

    def test_commitments_come_with_progress_and_streak(self):
        Commitment.objects.create(
            user=self.user, project=self.atlas, commitment_type="time", period="weekly", target=300
        )
        payload = self._dashboard()
        self.assertEqual(len(payload["commitments"]), 1)
        item = payload["commitments"][0]
        self.assertIn("percentage", item["progress"])
        self.assertIn("streak", item)
        self.assertEqual(item["commitment"]["target"]["name"], "Atlas API")
        self.assertEqual(item["commitment"]["period"], "weekly")

    def test_summary_windows_follow_the_users_local_day(self):
        self.user.profile.timezone = "Pacific/Kiritimati"
        self.user.profile.save(update_fields=["timezone"])
        # Monday 00:30 in Kiritimati, while the UTC date is still Sunday.
        now = datetime(2026, 1, 4, 10, 30, tzinfo=datetime_timezone.utc)
        Sessions.objects.create(
            user=self.user,
            project=self.atlas,
            start_time=now - timedelta(minutes=40),
            end_time=now - timedelta(minutes=10),
        )
        Sessions.objects.create(
            user=self.user,
            project=self.autumn,
            start_time=now - timedelta(hours=2),
            end_time=now - timedelta(hours=1),
        )
        with patch("core.services.dashboard.timezone.now", return_value=now):
            payload = self._dashboard()
        self.assertEqual(payload["today_total"], 30.0)
        self.assertEqual(payload["week_total"], 30.0)


    @freeze_time("2026-09-20 12:00:00+02:00")
    def test_timeline_endpoint_shows_a_running_timer_as_live(self):
        self._timer(self.atlas, subs=["auth"])
        response = self.client.get("/api/v2/reports/timeline/")
        self.assertEqual(response.status_code, 200)
        [lane] = response.json()["lanes"]
        self.assertEqual(lane["project"]["name"], "Atlas API")
        self.assertTrue(lane["blocks"][0]["is_live"])
        self.assertGreater(lane["live_minutes"], 0)
        self.assertIn("window_start", response.json())
        self.assertIn("window_end", response.json())


    def test_other_accounts_are_never_included(self):
        other = User.objects.create_user(username="other", email="other@example.com", password="pw")
        foreign = Projects.objects.create(user=other, name="Foreign")
        Sessions.objects.create(user=other, project=foreign, start_time=timezone.now() - timedelta(minutes=5))
        payload = self._dashboard()
        self.assertEqual(payload["active_timers_count"], 0)
        self.assertEqual(payload["active_timers"], [])


class OnThisDayApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="finrod", password="pw")
        self.project = Projects.objects.create(user=self.user, name="Atlas")

    def _session(self, start, project=None, minutes=30):
        start = datetime.fromisoformat(start)
        project = project or self.project
        return Sessions.objects.create(
            user=project.user, project=project, start_time=start, end_time=start + timedelta(minutes=minutes)
        ).pk

    def _days(self):
        self.client.force_login(self.user)
        response = self.client.get("/api/v2/on-this-day/")
        self.assertEqual(response.status_code, 200)
        return {d["date"]: [s["id"] for s in d["sessions"]] for d in response.json()["days"]}

    @freeze_time("2026-12-22T10:00:00Z")
    def test_same_local_day_in_earlier_years_only(self):
        # The account is in Europe/Prague, an hour ahead of UTC in winter.
        just_after_midnight = self._session("2024-12-21T23:30:00+00:00")
        evening = self._session("2024-12-22T20:00:00+00:00")
        oldest = self._session("2022-12-22T09:00:00+00:00")
        self._session("2024-12-22T23:30:00+00:00")  # The 23rd in Prague.
        self._session("2026-12-22T08:00:00+00:00")  # Today is not a memory.
        other = User.objects.create_user(username="other", email="other@example.com", password="pw")
        self._session("2024-12-22T09:00:00+00:00", Projects.objects.create(user=other, name="Theirs"))
        days = self._days()
        self.assertEqual(list(days), ["2024-12-22", "2022-12-22"])
        self.assertEqual(days, {"2024-12-22": [just_after_midnight, evening], "2022-12-22": [oldest]})

    @freeze_time("2028-02-29T10:00:00Z")
    def test_leap_day_looks_at_leap_years(self):
        leap = self._session("2024-02-29T09:00:00+00:00")
        self._session("2025-03-01T09:00:00+00:00")
        self.assertEqual(self._days(), {"2024-02-29": [leap]})
