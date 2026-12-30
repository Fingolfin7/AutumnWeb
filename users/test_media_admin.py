from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from core.models import MediaAccess


class MediaAccessAdminTests(TestCase):
    def setUp(self):
        self.target = User.objects.create_user("target")
        self.url = reverse("admin:auth_user_change", args=[self.target.pk])
        self.admin = User.objects.create_superuser("operator", email="operator@example.test")
        self.client.force_login(self.admin)

    def save_user(self, *enabled):
        grant = MediaAccess.objects.filter(user=self.target).first()
        data = {
            "username": self.target.username,
            "first_name": "Updated",
            "is_active": "on",
            "date_joined_0": "2026-01-01",
            "date_joined_1": "12:00:00",
            "profile-TOTAL_FORMS": 1,
            "profile-INITIAL_FORMS": 1,
            "profile-0-id": self.target.profile.pk,
            "profile-0-background_dimming": 55,
            "profile-0-default_filter_value": 1,
            "profile-0-default_filter_unit": "months",
            "profile-0-insights_default_filter_value": 1,
            "profile-0-insights_default_filter_unit": "months",
            "profile-0-default_chart_project_count": 5,
            "mediaaccess-TOTAL_FORMS": 1,
            "mediaaccess-INITIAL_FORMS": int(grant is not None),
            "mediaaccess-0-id": grant.pk if grant else "",
            **{f"mediaaccess-0-{field}": "on" for field in enabled},
        }
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 302)

    def test_superuser_can_grant_and_revoke_independently(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Session media access")
        for field in ("images", "audio", "transcription"):
            self.assertContains(response, f'name="mediaaccess-0-{field}"', count=1)
        self.save_user()
        self.assertFalse(MediaAccess.objects.exists())
        self.save_user("images", "transcription")
        grant = MediaAccess.objects.get(user=self.target)
        self.assertTrue(grant.images and grant.transcription)
        self.assertFalse(grant.audio)
        self.save_user("audio")
        grant.refresh_from_db()
        self.assertTrue(grant.audio)
        self.assertFalse(grant.images or grant.transcription)
        self.assertFalse(MediaAccess.objects.filter(user=self.admin).exists())

    def test_staff_with_model_permissions_cannot_grant_or_revoke(self):
        staff = User.objects.create_user("staff", email="staff@example.test", is_staff=True)
        staff.user_permissions.add(*Permission.objects.filter(
            codename__in=["change_user", "add_mediaaccess", "change_mediaaccess", "view_mediaaccess"]
        ))
        self.client.force_login(staff)
        self.assertNotContains(self.client.get(self.url), "mediaaccess-")
        self.save_user("images", "audio", "transcription")
        self.target.refresh_from_db()
        self.assertEqual(self.target.first_name, "Updated")
        self.assertFalse(MediaAccess.objects.exists())
        grant = MediaAccess.objects.create(user=self.target, audio=True)
        self.save_user("images")
        grant.refresh_from_db()
        self.assertTrue(grant.audio)
        self.assertFalse(grant.images or grant.transcription)
