"""Splitting a finished session in two."""

from datetime import datetime, timezone as dt_timezone

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import ProjectReading, Projects, Sessions, SubProjects
from core.services.sessions import SessionMutationService

UTC = dt_timezone.utc


class SessionSplitTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("splitter", email="splitter@example.test")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.project = Projects.objects.create(user=self.user, name="Thesis", metric_name="Words", metric_kind="total")
        self.other = Projects.objects.create(user=self.user, name="Admin")
        self.chapter = SubProjects.objects.create(user=self.user, name="Chapter 2", parent_project=self.project)
        self.session = SessionMutationService.create_session(
            user=self.user, project=self.project, is_active=False, subprojects=[self.chapter],
            start_time=datetime(2026, 11, 2, 9, tzinfo=UTC), end_time=datetime(2026, 11, 2, 12, tzinfo=UTC),
            note="Drafted the method section, then answered email.",
        )
        self.reading = ProjectReading.objects.create(
            project=self.project, session=self.session, value=1200, recorded_at=self.session.end_time
        )
        self.url = f"/api/v2/sessions/{self.session.pk}/split/"

    def test_split_keeps_time_note_allocations_and_reading_sensibly(self):
        response = self.client.post(self.url, {"at": "2026-11-02T11:15:00Z"}, format="json",
                                    HTTP_IF_MATCH=str(self.session.version))
        self.assertEqual(response.status_code, 200, response.data)
        first, second = response.data["first"], response.data["second"]
        self.assertEqual(first["id"], self.session.pk)
        self.assertEqual(first["uuid"], str(self.session.uuid))
        self.assertEqual((first["start"], first["end"]), ("2026-11-02T09:00:00+00:00", "2026-11-02T11:15:00+00:00"))
        self.assertEqual((second["start"], second["end"]), ("2026-11-02T11:15:00+00:00", "2026-11-02T12:00:00+00:00"))
        self.assertEqual(first["duration_minutes"] + second["duration_minutes"], 180)
        self.assertEqual(first["note"], "Drafted the method section, then answered email.")
        self.assertIsNone(second["note"])
        for half in (first, second):
            self.assertEqual([a["subproject_id"] for a in half["subproject_allocations"]], [self.chapter.pk])
        self.assertEqual(second["reading"]["id"], self.reading.pk)  # dated at the end, so it goes with it
        self.assertIsNone(first["reading"])
        self.assertEqual(first["version"], self.session.version + 1)

    def test_reassigning_a_half_and_moving_the_note(self):
        response = self.client.post(self.url, {
            "at": "2026-11-02T11:15:00Z", "note_to": "both", "second": {"project_id": self.other.pk},
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        second = response.data["second"]
        self.assertEqual(second["project"]["name"], "Admin")
        self.assertEqual(second["subproject_allocations"], [])
        self.assertEqual(second["note"], response.data["first"]["note"])
        # The reading stays on its project, now with the half that's still there.
        self.reading.refresh_from_db()
        self.assertEqual(self.reading.session_id, self.session.pk)

    def test_refuses_bad_splits_without_changing_anything(self):
        stranger = User.objects.create_user("stranger-split", email="stranger-split@example.test")
        theirs = Projects.objects.create(user=stranger, name="Theirs")
        cases = [
            ({"at": "2026-11-02T09:00:00Z"}, {}, 400),  # not inside
            ({"at": "2026-11-02T13:00:00Z"}, {}, 400),
            ({"at": "2026-11-02T10:00:00Z", "second": {"project_id": theirs.pk}}, {}, 404),
            ({"at": "2026-11-02T10:00:00Z"}, {"HTTP_IF_MATCH": "99"}, 409),
        ]
        for body, headers, expected in cases:
            self.assertEqual(self.client.post(self.url, body, format="json", **headers).status_code, expected, body)
        self.assertEqual(Sessions.objects.count(), 1)
        self.session.refresh_from_db()
        self.assertEqual(self.session.end_time, datetime(2026, 11, 2, 12, tzinfo=UTC))

        other_client = APIClient()
        other_client.force_authenticate(stranger)
        self.assertEqual(other_client.post(self.url, {"at": "2026-11-02T10:00:00Z"}, format="json").status_code, 404)

        timer = Sessions.objects.create(user=self.user, project=self.project, start_time=datetime(2026, 11, 3, 9, tzinfo=UTC))
        running = self.client.post(f"/api/v2/sessions/{timer.pk}/split/", {"at": "2026-11-03T09:30:00Z"}, format="json")
        self.assertEqual(running.status_code, 400)
