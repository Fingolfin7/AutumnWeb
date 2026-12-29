"""Collect provider-reported usage without recording prompts or responses."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta
from decimal import Decimal
import time

from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone

from core.models import RecommendationUsage

_attempts = ContextVar("recommendation_attempts", default=None)
_current = ContextVar("recommendation_attempt", default=None)
EMBEDDING_USD_PER_MILLION = {"text-embedding-3-small": "0.02"}


@contextmanager
def collect_attempts():
    rows = []
    token = _attempts.set(rows)
    try:
        yield rows
    finally:
        _attempts.reset(token)


@contextmanager
def provider_attempt(provider, model, effort="", auth_route="api_key"):
    row = dict(provider=provider, model=model, effort=effort, auth_route=auth_route, success=False)
    token = _current.set(row)
    started = time.perf_counter()
    try:
        yield
        row["success"] = True
    except Exception as exc:
        row["error_category"] = type(exc).__name__[:80]
        raise
    finally:
        row["duration_ms"] = max(0, round((time.perf_counter() - started) * 1000))
        _current.reset(token)
        if _attempts.get() is not None:
            _attempts.get().append(row)


def _get(value, name):
    return value.get(name) if isinstance(value, dict) else getattr(value, name, None)


def capture_usage(usage):
    row = _current.get()
    if row is None or usage is None:
        return
    details = _get(usage, "input_tokens_details")
    output_details = _get(usage, "output_tokens_details")
    fields = {
        "input_tokens": _get(usage, "input_tokens"),
        "output_tokens": _get(usage, "output_tokens"),
        "cached_input_tokens": _get(details, "cached_tokens"),
        "cache_write_tokens": _get(details, "cache_write_tokens"),
        "reasoning_tokens": _get(output_details, "reasoning_tokens"),
    }
    if fields["input_tokens"] is None:
        # Embedding responses report prompt_tokens and nothing else.
        fields["input_tokens"] = _get(usage, "prompt_tokens")
    for field, value in fields.items():
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            row[field] = value
    if row["model"] in EMBEDDING_USD_PER_MILLION and "input_tokens" in row:
        rate = EMBEDDING_USD_PER_MILLION[row["model"]]
        cost = row["input_tokens"] * Decimal(rate) / Decimal(1000000)
        row["estimated_cost_usd"] = cost.quantize(Decimal("0.00000001"))
        row["pricing"] = {"usd_per_million": {"input": rate}, "as_of": "2026-10-11",
                          "source": "https://developers.openai.com/api/docs/pricing"}
    if row["provider"] == "luna-search" and "input_tokens" in row:
        inputs = row["input_tokens"]
        cached = min(row.get("cached_input_tokens", 0), inputs)
        writes = min(row.get("cache_write_tokens", 0), inputs - cached)
        rates = {"input": "0.10", "cached": "0.01", "write": "0.125", "output": "0"}
        cost = ((inputs - cached - writes) * Decimal(rates["input"])
                + cached * Decimal(rates["cached"]) + writes * Decimal(rates["write"])) / Decimal(1000000)
        row["output_tokens"] = row.get("output_tokens", 0)
        row["estimated_cost_usd"] = cost.quantize(Decimal("0.00000001"))
        row["pricing"] = {"usd_per_million": rates, "as_of": "2026-11-18",
                          "source": "https://developers.openai.com/api/docs/guides/decisions"}
        return
    # Reasoning tokens are already included in output_tokens: never add twice.
    if row["model"] == "gpt-6-luna" and "input_tokens" in row and "output_tokens" in row:
        inputs, outputs = row["input_tokens"], row["output_tokens"]
        cached = min(row.get("cached_input_tokens", 0), inputs)
        writes = min(row.get("cache_write_tokens", 0), inputs - cached)
        rates = {"input": "0.10", "cached": "0.01", "write": "0.125", "output": "0.50"}
        if inputs > 272000:
            rates = {"input": "0.20", "cached": "0.02", "write": "0.25", "output": "0.75"}
        cost = ((inputs - cached - writes) * Decimal(rates["input"])
                + cached * Decimal(rates["cached"]) + writes * Decimal(rates["write"])
                + outputs * Decimal(rates["output"])) / Decimal(1000000)
        row["estimated_cost_usd"] = cost.quantize(Decimal("0.00000001"))
        row["pricing"] = {"usd_per_million": rates, "as_of": "2026-09-23",
                          "basis": "API-equivalent, not an OAuth bill",
                          "source": "https://developers.openai.com/api/docs/pricing",
                          "cache_detail_reported": details is not None,
                          "unreported_cache_writes": "not included"}


def recent_usage(user, days):
    return RecommendationUsage.objects.filter(
        user=user, created_at__gte=timezone.now() - timedelta(days=days)
    )


def media_usage(user, days):
    from core.models import TranscriptionAttempt
    from llm_insights.models import LLMMessage
    since = timezone.now() - timedelta(days=days)
    jobs = TranscriptionAttempt.objects.filter(user=user, created_at__gte=since)
    summary = jobs.aggregate(
        jobs=Count("job", distinct=True), attempts=Count("pk"),
        completed=Count("pk", filter=Q(status="done")),
        pending=Count("pk", filter=Q(status="pending")),
        failures=Count("pk", filter=Q(status__in=["failed", "unsaved"])),
        ms=Sum("duration_ms", filter=Q(estimated_usd__isnull=False)),
        cost=Sum("estimated_usd"),
    )
    summary["minutes"] = (summary.pop("ms") or 0) / 60000
    summary["estimated_usd"] = float(summary.pop("cost") or 0)
    tokens = {"prompt": 0, "response": 0, "cached": 0}
    messages = LLMMessage.objects.filter(chat__user=user, created_at__gte=since, role="assistant")
    for usage in messages.values_list("metadata__usage", flat=True).iterator():
        if isinstance(usage, dict):
            for key in tokens:
                value = usage.get(key)
                if type(value) is int and value > 0:
                    tokens[key] += value
    return {"transcription": summary, "insights_tokens": tokens}


def usage_summary(user, days):
    """Provider attempts grouped by how they were made, and cache hits per provider."""
    rows = recent_usage(user, days)
    attempts = rows.filter(event="attempt").values("provider", "model", "effort", "auth_route").annotate(
        calls=Count("id"), failures=Count("id", filter=Q(success=False)),
        known_usage=Count("input_tokens"), known_cost=Count("estimated_cost_usd"),
        input_tokens_total=Sum("input_tokens"), cached_tokens_total=Sum("cached_input_tokens"),
        output_tokens_total=Sum("output_tokens"), reasoning_tokens_total=Sum("reasoning_tokens"),
        cost_usd=Sum("estimated_cost_usd"), average_ms=Avg("duration_ms"),
    ).order_by("provider", "auth_route")
    hits = rows.filter(event="cache_hit").values("provider").annotate(count=Count("id")).order_by("provider")
    return {
        **media_usage(user, days),
        "days": days,
        "attempts": [dict(row, provider=_provider_label(row["provider"])) for row in attempts],
        "cache_hits": [dict(row, provider=_provider_label(row["provider"])) for row in hits],
    }


def _provider_label(provider):
    return {
        "luna-search": "Luna search ordering",
        "openai": "Search embeddings",
        "weekly-email": "Weekly email recap",
    }.get(provider, provider.title())
