from datetime import datetime, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from core.models import Projects, Sessions, SubProjects
from core.services.dashboard import (
    build_quick_starts,
    get_recent_dashboard_sessions,
)


class DashboardTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="finrod", password="pw")
        self.atlas = Projects.objects.create(user=self.user, name="Atlas API")
        self.autumn = Projects.objects.create(user=self.user, name="Autumn")


class RecentDashboardSessionSelectionTests(DashboardTestCase):
    def _session_at(self, project, day, minute=0):
        end = timezone.make_aware(datetime(2026, 7, day, 15, minute))
        return Sessions.objects.create(
            user=self.user,
            project=project,
            start_time=end - timedelta(minutes=30),
            end_time=end,
        )

    def _selected(self):
        return list(get_recent_dashboard_sessions(self.user))

    def test_newest_day_with_three_or_more_sessions_is_shown_alone_and_in_full(self):
        self._session_at(self.autumn, 24)
        newest = []
        for count in range(1, 7):
            newest.insert(0, self._session_at(self.atlas, 25, count))
            if count >= 3:
                with self.subTest(count=count):
                    self.assertEqual(self._selected(), newest)

    def test_sparse_newest_day_expands_across_nonconsecutive_dates_to_five(self):
        newest = [self._session_at(self.atlas, 25, minute) for minute in (1, 0)]
        middle = [self._session_at(self.autumn, 21, minute) for minute in (1, 0)]
        oldest = [self._session_at(self.atlas, 10, minute) for minute in (1, 0)]

        self.assertEqual(self._selected(), [*newest, *middle, oldest[0]])

    def test_active_and_other_users_sessions_are_excluded(self):
        completed = self._session_at(self.atlas, 25)
        Sessions.objects.create(
            user=self.user,
            project=self.autumn,
            start_time=timezone.now() - timedelta(minutes=10),
        )
        other_user = User.objects.create_user(
            username="other", email="other@example.com", password="pw"
        )
        other_project = Projects.objects.create(user=other_user, name="Other")
        Sessions.objects.create(
            user=other_user,
            project=other_project,
            start_time=timezone.now() - timedelta(minutes=20),
            end_time=timezone.now() - timedelta(minutes=5),
        )

        self.assertEqual(self._selected(), [completed])


class QuickStartTests(DashboardTestCase):
    def _session(self, project, subproject, running=False):
        start = timezone.now() - timedelta(hours=1)
        session = Sessions.objects.create(
            user=self.user,
            project=project,
            start_time=start,
            end_time=None if running else start + timedelta(minutes=30),
        )
        sub, _ = SubProjects.objects.get_or_create(
            user=self.user, parent_project=project, name=subproject
        )
        session.subprojects.add(sub)
        return session

    def test_repeated_work_on_one_combination_offers_one_chip(self):
        recent = [self._session(self.atlas, "auth"), self._session(self.atlas, "auth")]
        self.assertEqual(len(build_quick_starts(recent, [])), 1)

    def test_a_combination_already_running_is_not_offered(self):
        """Offering to start a timer that is on the clock is pure noise."""
        recent = [self._session(self.atlas, "auth"), self._session(self.autumn, "ui")]
        running = [self._session(self.atlas, "auth", running=True)]

        quick_starts = build_quick_starts(recent, running)

        self.assertEqual([s.project.name for s in quick_starts], ["Autumn"])
