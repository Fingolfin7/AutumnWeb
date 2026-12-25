"""The Sessions page's project picker: ``project_ids`` includes,
``exclude_project_ids`` excludes. They are separate fields so an exclude-only
request (old bookmarks, CLI calls) keeps its meaning."""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Projects, Sessions


class SessionListModeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="finrod", password="pw")
        self.atlas = Projects.objects.create(user=self.user, name="Atlas API")
        self.autumn = Projects.objects.create(user=self.user, name="Autumn")
        mirror = Projects.objects.create(user=self.user, name="Mirror")
        for project in (self.atlas, self.autumn, mirror):
            end = timezone.now() - timedelta(minutes=30)
            Sessions.objects.create(
                user=self.user,
                project=project,
                start_time=end - timedelta(minutes=30),
                end_time=end,
            )
        self.client.login(username="finrod", password="pw")

    def _sessions(self, params, status=200):
        response = self.client.get(reverse("api_v2:sessions"), params)
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_include_narrows_first_then_exclude_subtracts(self):
        body = self._sessions({
            "project_ids": f"{self.atlas.id},{self.autumn.id}",
            "exclude_project_ids": str(self.autumn.id),
        })
        self.assertEqual([row["project"]["name"] for row in body["sessions"]], ["Atlas API"])

    def test_junk_ids_are_a_validation_error_not_a_500(self):
        body = self._sessions({"project_ids": "not-a-number"}, status=400)
        self.assertEqual(body["error"]["code"], "validation_error")
        self.assertIn("project_ids", body["error"]["details"])

    def test_another_users_project_is_rejected_not_silently_empty(self):
        other = User.objects.create_user(
            username="curufin", email="curufin@example.com", password="pw"
        )
        theirs = Projects.objects.create(user=other, name="Forge")
        for field in ("project_ids", "exclude_project_ids"):
            with self.subTest(field=field):
                body = self._sessions({field: str(theirs.id)}, status=400)
                self.assertIn(field, body["error"]["details"])
