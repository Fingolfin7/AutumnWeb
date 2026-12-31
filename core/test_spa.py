import json
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from core import spa
from core.models import Context, MediaAccess

MANIFEST = {
    "src/main.tsx": {
        "file": "assets/main-abc123.js",
        "isEntry": True,
        "css": ["assets/main-def456.css"],
        "imports": ["_vendor-1.js"],
    },
    "_vendor-1.js": {"file": "assets/vendor-xyz.js"},
}


@mock.patch.object(spa, "manifest", return_value=MANIFEST)
class SpaViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("spa-user", "spa@example.com", "pw-12345!")
        Context.objects.create(user=self.user, name="Work")

    def test_anonymous_users_are_sent_to_login(self, _manifest):
        response = self.client.get("/sessions/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])

    def test_renders_bundle_and_bootstrap(self, _manifest):
        self.client.force_login(self.user)
        response = self.client.get("/sessions/")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('<div id="root"></div>', html)
        self.assertIn("/static/app/assets/main-abc123.js", html)
        self.assertIn("/static/app/assets/main-def456.css", html)
        self.assertIn('rel="modulepreload" href="/static/app/assets/vendor-xyz.js"', html)
        start = html.index('id="autumn-bootstrap"')
        blob = html[html.index(">", start) + 1 : html.index("</script>", start)]
        data = json.loads(blob)
        self.assertEqual(data["user"]["username"], "spa-user")
        self.assertEqual([c["name"] for c in data["contexts"]], ["Work"])
        self.assertTrue(data["csrf_token"])
        expected_start, expected_end = self.user.profile.default_filter_date_range()
        self.assertEqual(
            data["profile"]["default_chart_start_date"], expected_start.isoformat()
        )
        self.assertEqual(
            data["profile"]["default_chart_end_date"], expected_end.isoformat()
        )
        self.assertFalse(data["profile"]["openai_key_configured"])

    def test_missing_private_storage_only_warns_accounts_with_upload_access(self, _manifest):
        self.client.force_login(self.user)

        def permissions():
            return self.client.get("/timers/").context["bootstrap"]["media"]

        with self.settings(USE_S3=True, SESSION_MEDIA_BUCKET=""):
            self.assertFalse(permissions()["storage_unavailable"])
            MediaAccess.objects.create(user=self.user, images=True, audio=True, transcription=True)
            self.assertEqual(permissions(), {
                "images": False, "audio": False, "transcription": True, "storage_unavailable": True,
            })
        with self.settings(USE_S3=True, AWS_STORAGE_BUCKET_NAME="private", SESSION_MEDIA_BUCKET="private"):
            self.assertEqual(permissions(), {
                "images": True, "audio": True, "transcription": True, "storage_unavailable": False,
            })

    def test_unknown_paths_are_real_404s(self, _manifest):
        # Only the app's own pages serve it (core/urls.py points them at
        # spa); anything else is a server 404, signed in or not.
        self.assertEqual(self.client.get("/debug-session/").status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/no/such/page/").status_code, 404)

    def test_old_settings_bookmarks_redirect_with_their_query(self, _manifest):
        self.client.force_login(self.user)
        for old, section in (("profile", "account"), ("contexts", "contexts"), ("tags", "tags"), ("notifications", "notifications"), ("import", "import"), ("export", "export")):
            with self.subTest(old=old):
                self.assertRedirects(self.client.get(f"/{old}/?edit=7"), f"/settings/{section}/?edit=7")
        self.assertContains(self.client.get("/settings/ai/"), 'id="autumn-bootstrap"')
        self.assertEqual(self.client.get("/settings/unknown/").status_code, 404)

    def test_api_and_static_paths_are_not_swallowed(self, _manifest):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/api/v2/definitely-missing/").status_code, 404)
        missing_static = self.client.get("/static/app/assets/missing.js")
        self.assertEqual(missing_static.status_code, 404)
        self.assertNotIn(b'id="root"', missing_static.content)


    def test_server_rendered_pages_still_win(self, _manifest):
        self.client.force_login(self.user)
        response = self.client.get("/password-reset/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b'id="autumn-bootstrap"', response.content)


    def test_a_reminders_snooze_action_opens_its_dialog(self, _manifest):
        self.client.force_login(self.user)
        response = self.client.get("/notifications/schedules/7/snooze/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/notifications/?snooze=7")
