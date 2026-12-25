"""CSV download behind the Recommendation usage page."""
import csv

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.views.decorators.http import require_GET

from core.services.recommendation_usage import recent_usage

CSV_FIELDS = ["created_at", "provider", "event", "model", "effort", "auth_route", "success",
              "error_category", "duration_ms", "input_tokens", "cached_input_tokens", "cache_write_tokens",
              "output_tokens", "reasoning_tokens", "estimated_cost_usd", "pricing"]


@login_required
@require_GET
def recommendation_usage_csv(request, days):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="recommendation-usage.csv"'
    response["Cache-Control"] = "no-store"
    writer = csv.writer(response)
    writer.writerow(CSV_FIELDS)
    rows = recent_usage(request.user, min(days, 90)).order_by("created_at")
    for row in rows.values_list(*CSV_FIELDS).iterator():
        writer.writerow(row)
    return response
