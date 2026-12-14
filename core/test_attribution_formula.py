from datetime import datetime, timedelta, timezone as datetime_timezone

from django.contrib.auth import get_user_model
from django.test import TestCase

from core.attribution import (
    hierarchy_child_credit,
    report_attribution,
)
from core.models import Projects, Sessions, SessionSubproject, SubProjects


UTC = datetime_timezone.utc


class AttributionFormulaTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="attribution-formula"
        )
        self.project = Projects.objects.create(
            user=self.user, name="Weighted Project"
        )
        self.sub_a = SubProjects.objects.create(
            user=self.user, parent_project=self.project, name="A"
        )
        self.sub_b = SubProjects.objects.create(
            user=self.user, parent_project=self.project, name="B"
        )
        self.sub_c = SubProjects.objects.create(
            user=self.user, parent_project=self.project, name="C"
        )

    def _session(self, offset_seconds, duration_seconds):
        start = datetime(2026, 1, 1, 9, tzinfo=UTC) + timedelta(
            seconds=offset_seconds
        )
        return Sessions.objects.create(
            user=self.user,
            project=self.project,
            start_time=start,
            end_time=start + timedelta(seconds=duration_seconds),
            is_active=False,
        )

    def _link(self, session, subproject, allocation_bp):
        return SessionSubproject.objects.create(
            session=session,
            subproject=subproject,
            allocation_bp=allocation_bp,
        )


    def test_report_counts_split_sessions_once_and_keeps_unallocated_time(self):
        split = self._session(0, 40)
        self._link(split, self.sub_a, 2500)
        self._link(split, self.sub_b, 5000)
        plain = self._session(60, 10)
        self._session(90, 30)
        selected = Sessions.objects.filter(pk__in=[split.pk, plain.pk])
        with self.assertNumQueries(1):
            report = report_attribution(selected)[self.project.pk]
        second = 1_000_000 * 10_000
        self.assertEqual(report["total_numerator"], 50 * second)
        self.assertEqual(report["residual_numerator"], 20 * second)
        self.assertEqual(report["children"][self.sub_a.pk]["total_numerator"], 10 * second)
        self.assertEqual(report["children"][self.sub_b.pk]["total_numerator"], 20 * second)

    def test_hierarchy_children_receive_link_credit_without_residual(self):
        session = self._session(0, 40)
        self._link(session, self.sub_a, 2500)

        rows = hierarchy_child_credit(Sessions.objects.filter(pk=session.pk))

        self.assertEqual(
            rows,
            [
                {
                    "subproject_id": self.sub_a.id,
                    "total_numerator": 40 * 1000000 * 2500,
                    "total": timedelta(seconds=10),
                }
            ],
        )
