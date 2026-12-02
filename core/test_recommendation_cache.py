from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, SimpleTestCase, Client
from django.urls import reverse
from django.utils import timezone

from core.models import RecommendationCache, RecommendationUsage
from core.services.recommendation_cache import (
    get_or_generate, RecommendationPending, StaleRecommendation,
)
from core.services.recommendation_usage import collect_attempts, provider_attempt, capture_usage


class PersistentAdviceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("usage", email="usage@example.com")
        self.other = User.objects.create_user("other-usage", email="other-usage@example.com")
        self.generate = mock.Mock(return_value={"recommendations": []})

    def get(self, key="context", provider="luna", user=None, generate=None):
        return get_or_generate(user or self.user, provider, "all", key, generate or self.generate)

    def test_database_cache_survives_memory_clear_and_expires_after_30_minutes(self):
        self.get()
        cache.clear()
        self.get()
        self.generate.assert_called_once()
        self.assertEqual(RecommendationUsage.objects.filter(event="cache_hit").count(), 1)
        row = RecommendationCache.objects.get()
        self.assertEqual(row.expires_at - row.generated_at, timedelta(minutes=30))
        RecommendationCache.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.get()
        self.assertEqual(self.generate.call_count, 2)

    def test_context_provider_and_account_are_isolated(self):
        self.get()
        self.get(key="changed-note-or-description")
        self.get(provider="jev")
        self.get(user=self.other)
        self.assertEqual(self.generate.call_count, 4)
        self.assertEqual(RecommendationCache.objects.count(), 3)

    def test_inflight_request_does_not_launch_duplicate_and_released_result_is_reused(self):
        def generate():
            with self.assertRaises(RecommendationPending):
                self.get()
            return {"recommendations": []}
        self.get(generate=generate)
        self.get()
        self.generate.assert_not_called()


    def test_failure_is_recorded_without_content_and_has_cooldown(self):
        def generate():
            with provider_attempt("luna", "gpt-5.6-luna", "xhigh", "oauth"):
                raise TimeoutError("private prompt must not be saved")
        with self.assertRaises(TimeoutError):
            self.get(generate=generate)
        with self.assertRaises(RecommendationPending):
            self.get()
        row = RecommendationUsage.objects.get()
        self.assertEqual(row.error_category, "TimeoutError")
        self.assertIsNone(row.input_tokens)
        self.assertIsNone(row.estimated_cost_usd)

    def test_failure_keeps_last_good_result_for_next_attempts(self):
        good = {"recommendations": [{"candidate_id": "a"}]}
        self.get(generate=lambda: good)
        made_at = RecommendationCache.objects.get().generated_at
        failing = mock.Mock(side_effect=TimeoutError("usage limit"))
        for _ in range(2):  # the failure, then its cooldown
            with self.assertRaises(StaleRecommendation) as raised:
                self.get(key="state-changed", generate=failing)
            self.assertEqual((raised.exception.result, raised.exception.generated_at), (good, made_at))
        failing.assert_called_once()
        RecommendationCache.objects.update(lease_until=timezone.now())
        self.assertEqual(self.get(key="state-changed"), {"recommendations": []})


    def test_review_and_export_are_private(self):
        RecommendationUsage.objects.create(user=self.other, provider="secret-provider")
        RecommendationUsage.objects.create(user=self.user, provider="luna", model="gpt-5.6-luna", effort="xhigh", auth_route="oauth")
        url = reverse("recommendation_usage")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.user)
        for suffix in ("", "?format=csv", "?days=invalid"):
            response = self.client.get(url + suffix)
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, "secret-provider")
            self.assertContains(response, "luna" if suffix == "?format=csv" else "Luna")


    def test_manual_refresh_requires_post_csrf_and_only_expires_own_cache(self):
        self.get()
        self.get(user=self.other)
        self.client.force_login(self.user)
        url = "/api/v2/recommendations/luna/refresh/"
        self.assertEqual(self.client.get(url).status_code, 405)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.user)
        self.assertEqual(strict.post(url, "{}", content_type="application/json").status_code, 403)
        self.assertEqual(self.client.post(url, "{}", content_type="application/json").status_code, 200)
        self.assertLessEqual(RecommendationCache.objects.get(user=self.user).expires_at, timezone.now())
        self.assertGreater(RecommendationCache.objects.get(user=self.other).expires_at, timezone.now())


class UsageAccountingTests(SimpleTestCase):
    def test_gpt_6_luna_rates_and_historical_5_6_rates_are_distinct(self):
        usage = {"input_tokens": 1000, "output_tokens": 200,
                 "input_tokens_details": {"cached_tokens": 500},
                 "output_tokens_details": {"reasoning_tokens": 150}}
        row = self.measure(usage, model="gpt-6-luna")
        self.assertEqual(row["estimated_cost_usd"], Decimal("0.00015500"))
        self.assertEqual(self.measure(usage)["estimated_cost_usd"], Decimal("0.00035000"))
        row = self.measure({"input_tokens": 300000, "output_tokens": 1000}, model="gpt-6-luna")
        self.assertEqual(row["estimated_cost_usd"], Decimal("0.06075000"))
        row = self.measure({"input_tokens": 1000, "output_tokens": 0,
                            "input_tokens_details": {"cache_write_tokens": 1000}}, model="gpt-6-luna")
        self.assertEqual(row["estimated_cost_usd"], Decimal("0.00012500"))

    def measure(self, usage, provider="luna", model="gpt-5.6-luna"):
        with collect_attempts() as attempts:
            with provider_attempt(provider, model, "xhigh", "oauth"):
                capture_usage(usage)
        return attempts[0]

    def test_reasoning_is_not_double_counted_and_cached_input_is_discounted(self):
        row = self.measure({"input_tokens": 1000, "output_tokens": 200,
                            "input_tokens_details": {"cached_tokens": 500},
                            "output_tokens_details": {"reasoning_tokens": 150}})
        self.assertEqual(row["estimated_cost_usd"], Decimal("0.00035000"))
        self.assertEqual(row["reasoning_tokens"], 150)
