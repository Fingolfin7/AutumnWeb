"""Admin session edits bypass SessionMutationService, so the admin itself has
to version the session, mark commitments and validate allocations."""

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Commitment, Projects, SubProjects
from core.services import SessionMutationService


class AdminSessionChangeTests(TestCase):
    def setUp(self):
        user = User.objects.create_user(username="owner")
        project = Projects.objects.create(name="Proj", user=user)
        subprojects = [
            SubProjects.objects.create(name=name, user=user, parent_project=project)
            for name in ("Sub", "Sub2")
        ]
        self.commitment = Commitment.objects.create(
            user=user,
            project=project,
            commitment_type="time",
            period="weekly",
            target=300,
        )
        self.session = SessionMutationService.create_session(
            user=user,
            project=project,
            start_time=timezone.now(),
            end_time=timezone.now(),
            subprojects=subprojects,
        )
        self.client.force_login(
            User.objects.create_superuser(username="admin", password="pw", email="a@b.co")
        )

    def _post(self, **overrides):
        start = timezone.localtime(self.session.start_time)
        end = timezone.localtime(self.session.end_time)
        data = {
            "user": self.session.user_id,
            "project": self.session.project_id,
            "start_time_0": start.strftime("%Y-%m-%d"),
            "start_time_1": start.strftime("%H:%M:%S"),
            "end_time_0": end.strftime("%Y-%m-%d"),
            "end_time_1": end.strftime("%H:%M:%S"),
            "auto_stop_at_0": "",
            "auto_stop_at_1": "",
            "note": "posted-through-admin",
            "version": self.session.version,
            "subproject_links-TOTAL_FORMS": "2",
            "subproject_links-INITIAL_FORMS": "2",
            "subproject_links-MIN_NUM_FORMS": "0",
            "subproject_links-MAX_NUM_FORMS": "1000",
            "_save": "Save",
        }
        for index, link in enumerate(self.session.subproject_links.order_by("pk")):
            data[f"subproject_links-{index}-id"] = link.pk
            data[f"subproject_links-{index}-session"] = self.session.pk
            data[f"subproject_links-{index}-subproject"] = link.subproject_id
            data[f"subproject_links-{index}-allocation_bp"] = link.allocation_bp
        return self.client.post(
            reverse("admin:core_sessions_change", args=[self.session.pk]),
            {**data, **overrides},
        )

    def test_over_allocating_inline_is_refused_and_rolled_back(self):
        with self.assertLogs("django.request", "ERROR"), self.assertRaises(ValidationError):
            self._post(**{"subproject_links-0-allocation_bp": 9000})
        self.assertEqual(
            set(self.session.subproject_links.values_list("allocation_bp", flat=True)), {5000}
        )

    def test_admin_change_post_bumps_version_and_marks_commitment(self):
        version_before = self.session.version
        Commitment.objects.filter(pk=self.commitment.pk).update(needs_recompute=False)

        # 302 => save succeeded (200 means the form re-rendered with errors).
        self.assertEqual(self._post().status_code, 302)
        self.session.refresh_from_db()
        self.commitment.refresh_from_db()
        self.assertEqual(self.session.version, version_before + 1)
        self.assertTrue(self.commitment.needs_recompute)
