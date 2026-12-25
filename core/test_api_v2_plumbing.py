from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from core.api_v2.serializers import TimerRestartRequestSerializer


class SessionCorsTests(SimpleTestCase):
    @override_settings(CORS_ALLOWED_ORIGINS=["https://fingolfin7.github.io"])
    def test_cross_origin_session_patch_accepts_if_match(self):
        origin = "https://fingolfin7.github.io"
        response = self.client.options(
            reverse("api_v2:session-detail", args=[1]),
            HTTP_ORIGIN=origin,
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="PATCH",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization,content-type,if-match",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], origin)
        self.assertIn("PATCH", response.headers["Access-Control-Allow-Methods"])
        allowed_headers = {
            value.strip().lower()
            for value in response.headers["Access-Control-Allow-Headers"].split(",")
        }
        self.assertTrue({"authorization", "content-type", "if-match"} <= allowed_headers)


class V2EndpointTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="v2-user",
            password="password",
        )
        self.client = APIClient()

    def test_me_accepts_token_authentication(self):
        token = Token.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

        response = self.client.get(reverse("api_v2:me"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["id"], self.user.id)

    def test_me_unauthenticated_uses_v2_envelope(self):
        response = self.client.get(reverse("api_v2:me"))

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "not_authenticated")
        self.assertIsNone(response.json()["error"]["details"])

    def test_errors_say_what_went_wrong(self):
        self.client.force_login(self.user)
        projects = reverse("api_v2:projects")
        json_type = {"content_type": "application/json"}
        cases = (
            (self.client.get(f"{projects}999"), 404, "not_found", "Project 999 not found."),
            (self.client.get("/api/v2/nope/"), 404, "not_found", "Not found."),
            (self.client.put(projects), 405, "method_not_allowed", 'Method "PUT" not allowed.'),
            (self.client.post(projects, "{bad", **json_type), 400, "parse_error", "JSON parse error"),
            (self.client.post(projects, "x", content_type="text/plain"), 415, "unsupported_media_type", "text/plain"),
            (
                APIClient().get(projects, HTTP_AUTHORIZATION="Token nope"),
                401, "authentication_failed", "Invalid token.",
            ),
        )
        for response, status, code, message in cases:
            with self.subTest(code=code, message=message):
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json()["error"]["code"], code)
                self.assertIn(message, response.json()["error"]["message"])

    def test_timestamps_at_the_ends_of_the_calendar_are_invalid(self):
        for start in ("0001-01-01T00:00:00+05:00", "9999-12-31T23:00:00-05:00"):
            serializer = TimerRestartRequestSerializer(data={"start": start})
            self.assertFalse(serializer.is_valid())
