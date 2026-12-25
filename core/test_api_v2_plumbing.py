from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient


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
