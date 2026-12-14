"""Merges that would mix metrics or lose choices, stops that arrive after
another stop, and readings coming back with an undone session delete."""

from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import Context, ProjectReading, Projects, Sessions, Tag
from core.services.weekly_email import _quiet_projects


class ProjectMergeIntegrityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("merger", email="merger@example.test")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.work = Context.objects.create(user=self.user, name="Work")
        self.home = Context.objects.create(user=self.user, name="Home")

    def _merge(self, a, b, **extra):
        return self.client.post(
            "/api/v2/projects/merge/",
            {"source_ids": [a.pk, b.pk], "new_name": "Merged", **extra},
            format="json",
        )

    def test_incompatible_metrics_are_refused_and_nothing_changes(self):
        book = Projects.objects.create(user=self.user, name="Book", metric_name="Pages",
                                       metric_unit="pages", metric_kind="total", context=self.work)
        weight = Projects.objects.create(user=self.user, name="Weight", metric_name="Weight",
                                         metric_unit="kg", metric_kind="latest", context=self.work)
        ProjectReading.objects.create(project=book, value=10)
        ProjectReading.objects.create(project=weight, value=70)

        preview = self.client.get(f"/api/v2/projects/merge/preview/?source_ids={book.pk},{weight.pk}")
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(len(preview.data["blockers"]), 1)
        self.assertIn("same number", preview.data["blockers"][0])

        response = self._merge(book, weight)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Projects.objects.filter(user=self.user).count(), 2)
        self.assertEqual(sorted(ProjectReading.objects.values_list("project__name", flat=True)), ["Book", "Weight"])

        # Readings left after a metric was removed still count as a metric.
        Projects.objects.filter(pk=weight.pk).update(metric_name="", metric_unit="")
        self.assertEqual(self._merge(book, weight).status_code, 409)

    def test_differing_contexts_and_plans_need_a_choice_and_tags_are_kept(self):
        focus, deep = Tag.objects.create(user=self.user, name="focus"), Tag.objects.create(user=self.user, name="deep")
        a = Projects.objects.create(user=self.user, name="A", context=self.work, due_date=date(2027, 1, 1),
                                    metric_name="Words", metric_kind="total", metric_target=5000)
        b = Projects.objects.create(user=self.user, name="B", context=self.home, due_date=date(2027, 2, 1),
                                    estimate_minutes=600, metric_name="words", metric_kind="total", metric_target=8000)
        a.tags.add(focus)
        b.tags.add(deep, focus)

        preview = self.client.get(f"/api/v2/projects/merge/preview/?source_ids={a.pk},{b.pk}").data
        self.assertTrue(preview["context_conflict"])
        self.assertEqual(preview["plan_conflicts"], ["due_date", "metric_target"])
        self.assertEqual(preview["blockers"], [])
        self.assertEqual(preview["tags"], ["deep", "focus"])

        missing = self._merge(a, b)
        self.assertEqual(missing.status_code, 400)
        self.assertIn("context_id", missing.data["error"]["details"])
        missing_plan = self._merge(a, b, context_id=self.home.pk)
        self.assertEqual(missing_plan.status_code, 400)
        self.assertIn("plan_source_id", missing_plan.data["error"]["details"])
        self.assertTrue(Projects.objects.filter(pk__in=[a.pk, b.pk]).count() == 2)

        merged = self._merge(a, b, context_id=self.home.pk, plan_source_id=b.pk)
        self.assertEqual(merged.status_code, 201, merged.data)
        project = Projects.objects.get(pk=merged.data["id"])
        self.assertEqual(project.context, self.home)
        self.assertEqual(project.due_date, date(2027, 2, 1))
        self.assertEqual(project.metric_target, 8000)
        self.assertEqual(project.estimate_minutes, 600)
        self.assertEqual(sorted(project.tags.values_list("name", flat=True)), ["deep", "focus"])

    def test_preview_is_owner_scoped(self):
        stranger = User.objects.create_user("stranger", email="stranger@example.test")
        theirs = Projects.objects.create(user=stranger, name="Theirs")
        mine = Projects.objects.create(user=self.user, name="Mine")
        response = self.client.get(f"/api/v2/projects/merge/preview/?source_ids={mine.pk},{theirs.pk}")
        self.assertEqual(response.status_code, 400)


class StopAfterStopTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("stopper", email="stopper@example.test")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.project = Projects.objects.create(user=self.user, name="Run", metric_name="Distance", metric_unit="km")

    def test_a_late_stop_reports_what_it_could_not_save(self):
        timer = self.client.post("/api/v2/timers/", {"project_id": self.project.pk}, format="json").data
        url = f"/api/v2/timers/{timer['id']}/stop/"
        first = self.client.post(url, {"note": "Easy loop"}, format="json")
        self.assertEqual(first.status_code, 200)

        # A replay of the same stop is still a quiet success.
        self.assertEqual(self.client.post(url, {"note": "Easy loop"}, format="json").status_code, 200)
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 200)

        late = self.client.post(url, {"note": "Felt strong on the hill", "reading": 5.2}, format="json")
        self.assertEqual(late.status_code, 409)
        self.assertEqual(late.data["error"]["code"], "already_stopped")
        self.assertEqual(late.data["error"]["details"]["unsaved"], {"note": "Felt strong on the hill", "reading": 5.2})
        # A distinct shorter note that only sits inside the saved line is not saved.
        part = self.client.post(url, {"note": "loop"}, format="json")
        self.assertEqual(part.status_code, 409)
        self.assertEqual(part.data["error"]["details"]["unsaved"], {"note": "loop"})
        session = Sessions.objects.get(pk=timer["id"])
        self.assertEqual(session.note, "Easy loop")
        self.assertFalse(ProjectReading.objects.exists())


class UndoDeleteReadingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("undoer", email="undoer@example.test")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.project = Projects.objects.create(user=self.user, name="Diet", metric_name="Weight", metric_unit="kg")

    def _log(self, client, project, uuid, **extra):
        return client.post("/api/v2/sessions/", {
            "uuid": uuid, "project_id": project.pk,
            "start": "2026-11-01T09:00:00Z", "end": "2026-11-01T10:00:00Z", **extra,
        }, format="json")

    def test_rerecording_the_deleted_session_takes_its_reading_back_once(self):
        uuid = "2f1c3b0e-8a55-4d4b-9a51-6d2f3f7a9c10"
        created = self._log(self.client, self.project, uuid, reading=71.5)
        reading = ProjectReading.objects.get()
        self.assertEqual(self.client.delete(f"/api/v2/sessions/{created.data['id']}").status_code, 204)
        reading.refresh_from_db()
        self.assertIsNone(reading.session_id)  # kept on the project meanwhile

        # Another account re-using the uuid can't claim it.
        other = User.objects.create_user("other-undoer", email="other-undoer@example.test")
        other_client = APIClient()
        other_client.force_authenticate(other)
        other_project = Projects.objects.create(user=other, name="Diet", metric_name="Weight")
        self.assertEqual(self._log(other_client, other_project, uuid).status_code, 201)
        reading.refresh_from_db()
        self.assertIsNone(reading.session_id)

        restored = self._log(self.client, self.project, uuid)  # Undo sends no reading
        self.assertEqual(restored.status_code, 201)
        self.assertEqual(restored.data["reading"]["id"], reading.pk)
        # Sending the same reading again doesn't duplicate it either.
        again = self.client.delete(f"/api/v2/sessions/{restored.data['id']}")
        self.assertEqual(again.status_code, 204)
        self.assertEqual(self._log(self.client, self.project, uuid, reading=71.5).status_code, 201)
        self.assertEqual(ProjectReading.objects.filter(project=self.project).count(), 1)


class QuietProjectsDueSoonTests(TestCase):
    def test_overdue_or_due_soon_projects_are_not_quiet(self):
        user = User.objects.create_user("quiet", email="quiet@example.test")
        now = timezone.now()
        long_ago = now - timedelta(days=90)
        today = now.date()
        for name, due in (("Idle", None), ("Overdue", today - timedelta(days=3)),
                          ("Soon", today + timedelta(days=14)), ("Later", today + timedelta(days=15))):
            Projects.objects.create(user=user, name=name, start_date=long_ago, due_date=due)
        self.assertEqual(sorted(_quiet_projects(user, now, today)), ["Idle", "Later"])
