"""Session totals for the weekly review."""

from __future__ import annotations

from django.db.models import Count, Sum

from core.chart_reports import duration_expression
from core.models import Sessions


def summarize_completed_sessions(user, start, end) -> dict:
    """Summarize sessions that ended in ``[start, end)``, two aware instants."""
    sessions = Sessions.objects.filter(
        user=user,
        end_time__gte=start,
        end_time__lt=end,
    )
    aggregate = sessions.aggregate(
        total=Sum(duration_expression()),
        session_count=Count("pk"),
    )
    duration = aggregate["total"]
    total_minutes = round(duration.total_seconds() / 60, 2) if duration else 0.0
    per_project = []
    for row in sessions.values("project_id", "project__name").annotate(
        total=Sum(duration_expression()),
        session_count=Count("pk"),
    ):
        per_project.append(
            {
                "project_id": row["project_id"],
                "project_name": row["project__name"],
                "total_minutes": round(row["total"].total_seconds() / 60, 2),
                "session_count": row["session_count"],
            }
        )
    per_project.sort(
        key=lambda row: (
            -row["total_minutes"],
            row["project_name"],
            row["project_id"],
        )
    )
    return {
        "total_minutes": total_minutes,
        "project_count": len(per_project),
        "session_count": aggregate["session_count"],
        "per_project": per_project,
    }
