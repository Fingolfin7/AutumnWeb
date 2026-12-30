from datetime import date
from unittest.mock import Mock, patch
import re
import shutil
import tempfile
from io import BytesIO

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from PIL import Image
from rest_framework.test import APIClient

from users import codex_auth
from users.auth_backends import EmailOrUsernameModelBackend
from users.models import Profile


class SessionUserTests(TestCase):
    def test_timezone_is_loaded_with_the_session_user(self):
        backend = EmailOrUsernameModelBackend()
        user = User.objects.create_user(username="session-user")
        expected = user.profile.timezone
        with self.assertNumQueries(1):
            self.assertEqual(backend.get_user(user.pk).profile.timezone, expected)
        user.is_active = False
        user.save()
        self.assertIsNone(backend.get_user(user.pk))
        self.assertIsNone(backend.get_user(-1))


class DefaultFilterRangeTests(SimpleTestCase):
    def test_day_and_week_ranges_count_today(self):
        today = date(2026, 1, 7)
        cases = (
            (1, "days", today),
            (7, "days", date(2026, 1, 1)),
            (1, "weeks", date(2026, 1, 1)),
            (2, "weeks", date(2025, 12, 25)),
            (1, "months", date(2025, 12, 7)),
            (1, "years", date(2025, 1, 7)),
        )
        with patch("users.models.timezone.localdate", return_value=today):
            for value, unit, start in cases:
                with self.subTest(value=value, unit=unit):
                    profile = Profile(
                        default_filter_value=value, default_filter_unit=unit,
                        insights_default_filter_value=value, insights_default_filter_unit=unit,
                    )
                    self.assertEqual(profile.default_filter_date_range(), (start, today))
                    self.assertEqual(profile.insights_default_filter_date_range(), (start, today))


class CodexAuthTests(SimpleTestCase):
    def test_shared_profile_token_refresh_saves_encrypted_bundle(self):
        profile = Mock()
        bundle = {"access_token": "old", "refresh_token": "refresh", "id_token": "id"}
        renewed = {**bundle, "access_token": "new"}
        profile.get_api_key.return_value = codex_auth.serialize_token_bundle(bundle)
        with patch("users.codex_auth.access_token_expires_soon", return_value=True), patch(
            "users.codex_auth.refresh_token_bundle", return_value=renewed
        ):
            self.assertEqual(codex_auth.get_profile_access_token(profile), "new")
        profile.set_api_key.assert_called_once_with("openai_chatgpt", codex_auth.serialize_token_bundle(renewed))
        profile.save.assert_called_once_with(update_fields=["openai_chatgpt_token_enc"])

    @patch("users.codex_auth.requests.post")
    def test_poll_device_code_login_exchanges_code_for_tokens(self, post):
        poll_response = Mock(
            ok=True,
            status_code=200,
            json=lambda: {
                "authorization_code": "auth-code",
                "code_verifier": "verifier",
            },
        )
        exchange_response = Mock(
            ok=True,
            status_code=200,
            json=lambda: {
                "id_token": "id-token",
                "access_token": "access-token",
                "refresh_token": "refresh-token",
            },
        )
        post.side_effect = [poll_response, exchange_response]

        bundle = codex_auth.poll_device_code_login(
            {
                "device_auth_id": "device-auth-1",
                "user_code": "CODE-123",
                "expires_at": "2099-01-01T00:00:00+00:00",
            }
        )

        self.assertEqual(bundle["access_token"], "access-token")
        self.assertEqual(bundle["refresh_token"], "refresh-token")


class ProfileSaveTests(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        self.override = override_settings(
            MEDIA_ROOT=self.media_root,
            USE_S3=False,
            STORAGES={
                "default": {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                },
                "staticfiles": {
                    "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
                },
            },
        )
        self.override.enable()
        self.user = User.objects.create_user(
            username="profile-user",
            email="profile@example.com",
            password="test-pass-123",
        )
        self.user.profile.ai_features_enabled = True
        self.user.profile.set_api_key("openai", "test-openai-key")
        self.user.profile.save(
            update_fields=["ai_features_enabled", "openai_api_key_enc"]
        )
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def _profile_image(self):
        buf = BytesIO()
        Image.new("RGB", (12, 12), color=(0, 128, 170)).save(buf, format="PNG")
        return SimpleUploadedFile(
            "avatar.png",
            buf.getvalue(),
            content_type="image/png",
        )

    def test_anonymous_profile_redirects_to_login(self):
        response = self.client.get(reverse("profile"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_account_avatar_background_and_api_key_save_through_their_endpoints(self):
        account = self.api.patch(
            "/api/v2/me/account/",
            {"username": "updated-user", "email": "updated@example.com"},
            format="json",
        )
        self.assertEqual(account.status_code, 200, account.content)
        avatar = self.api.put("/api/v2/me/avatar/", {"image": self._profile_image()}, format="multipart")
        self.assertEqual(avatar.status_code, 200, avatar.content)
        prefs = self.api.patch(
            "/api/v2/me/preferences/",
            {"automatic_background": True, "bing_background": True, "background_dimming": 30},
            format="json",
        )
        self.assertEqual(prefs.status_code, 200, prefs.content)
        key = self.api.put("/api/v2/me/api-keys/openai", {"key": "profile-openai-key"}, format="json")
        self.assertEqual(key.status_code, 200, key.content)

        self.user.refresh_from_db()
        profile = self.user.profile
        profile.refresh_from_db()
        self.assertEqual(self.user.username, "updated-user")
        self.assertEqual(self.user.email, "updated@example.com")
        self.assertTrue(profile.image.name.startswith("profile_pics/"))
        self.assertTrue(profile.automatic_background)
        self.assertTrue(profile.bing_background)
        self.assertFalse(profile.nasa_apod_background)
        self.assertEqual(profile.background_dimming, 30)
        self.assertEqual(profile.get_api_key("openai"), "profile-openai-key")

    def test_removing_the_background_image_clears_the_field_and_deletes_the_file_after_commit(self):
        profile = self.user.profile
        profile.background_image = self._profile_image()
        profile.save(update_fields=["background_image"])
        old_image_name = profile.background_image.name
        storage = profile.background_image.storage
        self.assertTrue(storage.exists(old_image_name))

        with self.captureOnCommitCallbacks(execute=True):
            response = self.api.delete("/api/v2/me/background/")

        self.assertEqual(response.status_code, 200, response.content)
        profile.refresh_from_db()
        self.assertFalse(profile.background_image)
        self.assertFalse(storage.exists(old_image_name))

    def test_saved_chart_defaults_reach_the_api(self):
        profile = self.user.profile
        profile.default_filter_value = 2
        profile.default_filter_unit = "quarter_to_date"
        profile.default_chart_project_count = 11
        profile.save()

        expected_start, expected_end = profile.default_filter_date_range()
        me = self.api.get("/api/v2/me/").json()
        self.assertEqual(me["default_chart_start_date"], expected_start.isoformat())
        self.assertEqual(me["default_chart_end_date"], expected_end.isoformat())
        preferences = self.api.get("/api/v2/me/preferences/").json()
        self.assertEqual(preferences["default_chart_project_count"], 11)
        self.assertEqual(preferences["default_filter_unit"], "quarter_to_date")

    def test_an_api_key_is_refused_when_ai_is_disabled(self):
        profile = self.user.profile
        profile.ai_features_enabled = False
        profile.save(update_fields=["ai_features_enabled"])

        response = self.api.put("/api/v2/me/api-keys/openai", {"key": "should-not-save"}, format="json")

        self.assertEqual(response.status_code, 403)
        profile.refresh_from_db()
        self.assertEqual(profile.get_api_key("openai"), "test-openai-key")

    @patch("core.api_v2.views.account.start_device_code_login")
    def test_chatgpt_login_is_blocked_without_ai(self, start_login):
        start_login.return_value = {
            "verification_url": "https://auth.openai.com/codex/device",
            "user_code": "CODE-123",
            "device_auth_id": "device-auth-1",
            "interval": 5,
            "expires_at": "2099-01-01T00:00:00+00:00",
        }
        started = self.api.post("/api/v2/me/chatgpt-login/", {}, format="json")
        self.assertEqual(started.status_code, 201, started.content)

        start_login.reset_mock()
        profile = self.user.profile
        profile.ai_features_enabled = False
        profile.save()
        blocked = self.api.post("/api/v2/me/chatgpt-login/", {}, format="json")
        self.assertEqual(blocked.status_code, 403)
        start_login.assert_not_called()


@override_settings(ALLOW_REGISTRATION=True)
class EmailIdentityTests(TestCase):
    def test_registration_rejects_an_email_already_in_use(self):
        User.objects.create_user(username="finrod", email="finrod@example.com", password="pw")
        response = self._register(username="impostor", email="Finrod@Example.com")
        self.assertContains(response, "An account already uses this email.")
        self.assertFalse(User.objects.filter(username="impostor").exists())

    def _register(self, username="finrod", email="finrod@example.com", **extra):
        password = "a-long-pass-phrase"
        return self.client.post("/register/", {"username": username, "email": email,
                                               "password1": password, "password2": password}, **extra)

    def test_sign_up_waits_for_the_emailed_link_then_logs_in(self):
        User.objects.create_superuser("owner", "owner@example.com", "pw")
        self._register()
        user = User.objects.get(username="finrod")
        self.assertFalse(user.is_active)
        self.assertContains(self.client.post("/login/", {"username": "finrod", "password": "a-long-pass-phrase"}),
                            "Get a new confirmation link")

        link = re.search(r"https?://\S+/register/confirm/\S+/", mail.outbox[0].body).group(0)
        response = self.client.get(link)
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))
        self.assertEqual(mail.outbox[-1].to, ["owner@example.com"])
        self.assertRedirects(self.client.get(link), "/login/", fetch_redirect_response=False)

    def test_an_unconfirmed_sign_up_cannot_hold_an_email(self):
        self._register(username="squatter", email="finrod@example.com")
        self._register(username="finrod", email="Finrod@example.com")
        self.assertFalse(User.objects.filter(username="squatter").exists())
        self.assertTrue(User.objects.filter(username="finrod").exists())

    def test_sign_ups_are_limited_per_address(self):
        cache.clear()
        for n in range(5):
            self._register(username=f"user{n}", email=f"user{n}@example.com", REMOTE_ADDR="203.0.113.9")
        response = self._register(username="user5", email="user5@example.com", REMOTE_ADDR="203.0.113.9")
        self.assertEqual(response.status_code, 429)
        self.assertFalse(User.objects.filter(username="user5").exists())

    def test_changing_the_email_tells_the_old_address(self):
        user = User.objects.create_user(username="finrod", email="old@example.com", password="pw")
        api = APIClient()
        api.force_authenticate(user)
        api.patch("/api/v2/me/account/", {"email": "new@example.com"}, format="json")
        self.assertEqual(mail.outbox[0].to, ["old@example.com"])
        self.assertIn("new@example.com", mail.outbox[0].body)
