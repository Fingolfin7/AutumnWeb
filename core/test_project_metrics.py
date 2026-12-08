from datetime import datetime, timezone as dt_timezone

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import ProjectReading, Projects, Sessions
from core.services.destructive import DestructiveMutationService
from core.services.sessions import SessionMutationService


class ProjectMetricsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('metric-user', email='metric@example.test')
        self.other = User.objects.create_user('metric-other', email='other-metric@example.test')
        self.project = Projects.objects.create(user=self.user, name='Metric', metric_name='Pages')
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_reading_security_and_summary(self):
        other_project = Projects.objects.create(user=self.other, name='Other', metric_name='Count')
        foreign = ProjectReading.objects.create(project=other_project, value=9)
        own_other = Projects.objects.create(user=self.user, name='Different')
        session = Sessions.objects.create(user=self.user, project=own_other)
        url = f'/api/v2/projects/{self.project.pk}/readings/'
        self.assertEqual(self.client.get(f'/api/v2/projects/{other_project.pk}/readings/').status_code, 404)
        self.assertEqual(self.client.patch(f'{url}{foreign.pk}/', {'value': 1}, format='json').status_code, 404)
        self.assertEqual(self.client.post(url, {'value': 1, 'session_id': session.pk}, format='json').status_code, 400)
        self.assertEqual(self.client.post(f'/api/v2/projects/{own_other.pk}/readings/', {'value': 1}, format='json').status_code, 400)
        self.assertEqual(self.client.post(url, {'value': 2, 'recorded_at': '2026-01-01T00:00:00Z'}, format='json').status_code, 201)
        self.assertEqual(self.client.post(url, {'value': 3, 'recorded_at': '2026-01-02T00:00:00Z'}, format='json').status_code, 201)
        detail = f'/api/v2/projects/{self.project.pk}'
        self.assertEqual(self.client.get(detail).data['metric_summary']['current'], 3)
        Projects.objects.filter(pk=self.project.pk).update(metric_kind='total')
        self.assertEqual(self.client.get(detail).data['metric_summary']['current'], 5)

    def test_merge_preserves_readings(self):
        other = Projects.objects.create(user=self.user, name='Second')
        reading = ProjectReading.objects.create(project=self.project, value=7)
        merged, _ = DestructiveMutationService.merge_projects(user=self.user, project1_name=self.project.name, project2_name=other.name, new_project_name='Merged')
        reading.refresh_from_db()
        self.assertEqual(reading.project_id, merged.pk)
        self.assertEqual(merged.metric_name, 'Pages')

    def test_moving_a_session_detaches_its_reading(self):
        other = Projects.objects.create(user=self.user, name='Second')
        session = Sessions.objects.create(user=self.user, project=self.project)
        reading = ProjectReading.objects.create(project=self.project, session=session, value=1)
        SessionMutationService.mutate_session(session.pk, user=self.user, project=other)
        reading.refresh_from_db()
        self.assertIsNone(reading.session_id)

    def test_stopping_or_logging_a_session_can_log_a_reading(self):
        timer = self.client.post('/api/v2/timers/', {'project_id': self.project.pk}, format='json').data
        stopped = self.client.post(f"/api/v2/timers/{timer['id']}/stop/", {'reading': 64.5}, format='json')
        self.assertEqual(stopped.status_code, 200)
        self.assertEqual(stopped.data['reading']['value'], 64.5)
        reading = ProjectReading.objects.get(session_id=timer['id'])
        self.assertEqual(reading.recorded_at.isoformat(), stopped.data['end'])
        listed = self.client.get('/api/v2/sessions/').data['sessions']
        self.assertEqual(listed[0]['reading']['name'], 'Pages')

        plain = Projects.objects.create(user=self.user, name='Plain')
        logged = self.client.post('/api/v2/sessions/', {
            'project_id': plain.pk, 'start': '2026-01-01T09:00:00Z', 'end': '2026-01-01T10:00:00Z', 'reading': 3,
        }, format='json')
        self.assertEqual(logged.status_code, 400)  # no metric to log it in
        self.assertFalse(Sessions.objects.filter(project=plain).exists())

    def test_editing_a_session_sets_changes_and_removes_its_reading(self):
        session = SessionMutationService.create_session(
            user=self.user, project=self.project, is_active=False,
            start_time=datetime(2026, 1, 1, 9, tzinfo=dt_timezone.utc), end_time=datetime(2026, 1, 1, 10, tzinfo=dt_timezone.utc),
        )
        url = f'/api/v2/sessions/{session.pk}'
        for value in (61, 62.5):
            self.assertEqual(self.client.patch(url, {'reading': value}, format='json').data['reading']['value'], value)
        self.assertEqual(ProjectReading.objects.get(session=session).recorded_at, session.end_time)
        self.assertIsNone(self.client.patch(url, {'reading': None}, format='json').data['reading'])
        self.assertFalse(ProjectReading.objects.exists())
