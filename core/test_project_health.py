"""Home's project health and the weekly review's metric progress."""

from datetime import date, datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from freezegun import freeze_time
from rest_framework.test import APIClient

from core.models import Context, ProjectReading, Projects
from core.services.project_health import project_health
from core.services.sessions import SessionMutationService

UTC = dt_timezone.utc


class ProjectHealthTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("healthy", email="healthy@example.test")
        self.now = datetime(2026, 12, 1, 12, tzinfo=UTC)
        self.today = date(2026, 12, 1)

    def _health(self):
        return {
            row["project"]["name"]: (row["severity"], row["reasons"])
            for row in project_health(Projects.objects.filter(user=self.user), today=self.today, now=self.now)
        }

    def test_flags_deadlines_budgets_and_targets_falling_behind(self):
        Projects.objects.create(user=self.user, name="Late", due_date=date(2026, 11, 28))
        Projects.objects.create(user=self.user, name="Soon", due_date=date(2026, 12, 10))
        Projects.objects.create(user=self.user, name="Far", due_date=date(2027, 3, 1))
        Projects.objects.create(user=self.user, name="Paused", status="paused", due_date=date(2026, 11, 1))
        spent = Projects.objects.create(user=self.user, name="Spent", estimate_minutes=60)
        SessionMutationService.create_session(
            user=self.user, project=spent, is_active=False,
            start_time=self.now - timedelta(hours=3), end_time=self.now - timedelta(hours=1, minutes=30),
        )
        book = Projects.objects.create(user=self.user, name="Book", due_date=date(2026, 12, 31), metric_name="Pages",
                                       metric_kind="total", metric_target=300)
        ProjectReading.objects.create(project=book, value=20, recorded_at=self.now - timedelta(days=5))
        diet = Projects.objects.create(user=self.user, name="Diet", due_date=date(2027, 1, 30), metric_name="Weight",
                                       metric_unit="kg", metric_start=80, metric_target=70)
        ProjectReading.objects.create(project=diet, value=79.5, recorded_at=self.now - timedelta(days=40))
        ProjectReading.objects.create(project=diet, value=79, recorded_at=self.now - timedelta(days=2))
        on_pace = Projects.objects.create(user=self.user, name="Cut", due_date=date(2027, 1, 30), metric_name="Weight",
                                          metric_start=80, metric_target=78)
        ProjectReading.objects.create(project=on_pace, value=80, recorded_at=self.now - timedelta(days=40))
        ProjectReading.objects.create(project=on_pace, value=79, recorded_at=self.now - timedelta(days=1))

        health = self._health()
        self.assertEqual(list(health), ["Late", "Spent", "Soon", "Book", "Diet"])
        self.assertEqual(health["Late"], ("late", ["3 days late"]))
        self.assertEqual(health["Spent"], ("late", ["time budget used up (30m over)"]))
        self.assertEqual(health["Soon"], ("soon", ["due in 9 days"]))
        self.assertEqual(health["Book"][0], "watch")
        self.assertIn("Pages behind, about 41.43 of 300", health["Book"][1][0])
        # A downward target: 80 → 70 losing 0.5 kg a month won't get there.
        self.assertEqual(health["Diet"][0], "watch")
        self.assertIn("Weight behind", health["Diet"][1][0])

    def test_dashboard_respects_the_context(self):
        work = Context.objects.create(user=self.user, name="Work")
        home = Context.objects.create(user=self.user, name="Home")
        due = timezone.localdate() + timedelta(days=2)
        Projects.objects.create(user=self.user, name="Report", context=work, due_date=due)
        Projects.objects.create(user=self.user, name="Garden", context=home, due_date=due)
        client = APIClient()
        client.force_authenticate(self.user)
        everything = client.get("/api/v2/dashboard/").data["project_health"]
        self.assertEqual(sorted(row["project"]["name"] for row in everything), ["Garden", "Report"])
        scoped = client.get(f"/api/v2/dashboard/?context={work.pk}").data["project_health"]
        self.assertEqual([row["project"]["name"] for row in scoped], ["Report"])


class WeeklyMetricProgressTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("weekly-metrics", email="weekly-metrics@example.test")
        self.user.profile.timezone = "America/New_York"
        self.user.profile.save()
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.zone = ZoneInfo("America/New_York")

    def _at(self, day, hour, minute=0):
        return datetime(2026, 11, day, hour, minute, tzinfo=self.zone)

    @freeze_time("2026-11-20 12:00:00")
    def test_week_against_previous_weeks_in_the_account_timezone(self):
        book = Projects.objects.create(user=self.user, name="Book", metric_name="Pages", metric_unit="pages",
                                       metric_kind="total", metric_target=500, due_date=date(2026, 12, 13))
        # Reviewed week: Mon 9 Nov to Sun 15 Nov, New York time.
        ProjectReading.objects.create(project=book, value=30, recorded_at=self._at(9, 8))
        # Late Sunday evening locally is already Monday in UTC: still this week.
        ProjectReading.objects.create(project=book, value=20, recorded_at=self._at(15, 23, 30))
        ProjectReading.objects.create(project=book, value=40, recorded_at=self._at(3, 9))   # week before
        ProjectReading.objects.create(project=book, value=99, recorded_at=self._at(16, 0, 30))  # next week
        diet = Projects.objects.create(user=self.user, name="Diet", metric_name="Weight", metric_unit="kg",
                                       metric_start=80, metric_target=70)
        ProjectReading.objects.create(project=diet, value=79, recorded_at=self._at(6, 7))
        ProjectReading.objects.create(project=diet, value=78.2, recorded_at=self._at(14, 7))
        SessionMutationService.create_session(
            user=self.user, project=book, is_active=False,
            start_time=self._at(10, 19), end_time=self._at(10, 20, 30),
        )

        review = self.client.get("/api/v2/reports/weekly-review/?week=2026-11-09")
        self.assertEqual(review.status_code, 200)
        rows = {row["project"]["name"]: row for row in review.data["metrics"]}
        pages = rows["Book"]
        self.assertEqual(pages["week_change"], 50)
        self.assertEqual(pages["previous_changes"], [40, 0, 0, 0])
        self.assertEqual(pages["usual_change"], 10)
        self.assertEqual(pages["current"], 90)
        self.assertEqual(pages["remaining"], 410)
        self.assertAlmostEqual(pages["needed_per_week"], 410 / 4)  # 15 Nov to 13 Dec
        self.assertEqual(pages["minutes"], 90)
        weight = rows["Diet"]
        self.assertAlmostEqual(weight["week_change"], -0.8)
        self.assertAlmostEqual(weight["toward_target"], 0.8)  # down is toward a lower target
        self.assertAlmostEqual(weight["remaining"], 8.2)
