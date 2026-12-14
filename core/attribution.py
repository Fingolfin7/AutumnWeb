"""Query helpers for weighted subproject attribution.

All weighted paths aggregate elapsed microseconds multiplied by basis points as
BIGINT numerators.  Division by ``BASIS_POINTS`` happens before callers perform
their existing minutes/hours conversion.
"""

from __future__ import annotations

from datetime import timedelta, timezone as datetime_timezone
from itertools import chain, groupby
from operator import itemgetter

from django.db.models import (
    BigIntegerField,
    Case,
    ExpressionWrapper,
    F,
    Func,
    IntegerField,
    OuterRef,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Cast, Coalesce, TruncDate

from core.models import Sessions, SessionSubproject


BASIS_POINTS = 10000
NO_SUBPROJECT = "no subproject"


class _ElapsedMicroseconds(Func):
    """Portable BIGINT elapsed-time expression for supported databases."""

    output_field = BigIntegerField()

    def as_sqlite(self, compiler, connection, **extra_context):
        end_sql, end_params = compiler.compile(self.source_expressions[0])
        start_sql, start_params = compiler.compile(self.source_expressions[1])
        return (
            f"django_timestamp_diff({end_sql}, {start_sql})",
            [*end_params, *start_params],
        )

    def as_postgresql(self, compiler, connection, **extra_context):
        end_sql, end_params = compiler.compile(self.source_expressions[0])
        start_sql, start_params = compiler.compile(self.source_expressions[1])
        return (
            "CAST(EXTRACT(EPOCH FROM "
            f"({end_sql} - {start_sql})) * 1000000 AS bigint)",
            [*end_params, *start_params],
        )


def _elapsed_microseconds():
    return _ElapsedMicroseconds(F("end_time"), F("start_time"))


def duration_from_numerator(numerator):
    """Divide the BIGINT numerator before the existing unit conversion."""

    if not numerator:
        return timedelta(0)
    whole_microseconds, remainder = divmod(numerator, BASIS_POINTS)
    if remainder == 0:
        return timedelta(microseconds=whole_microseconds)
    return timedelta(microseconds=numerator / BASIS_POINTS)


def _reanchor(sessions_qs):
    return Sessions.objects.filter(
        pk__in=sessions_qs.order_by().values("pk")
    ).order_by()


def _with_allocation_total(sessions):
    allocation_totals = (
        SessionSubproject.objects.filter(session_id=OuterRef("pk"))
        .order_by()
        .values("session_id")
        .annotate(total=Sum("allocation_bp"))
        .values("total")
    )
    return sessions.annotate(
        _allocation_total=Coalesce(
            Subquery(allocation_totals, output_field=IntegerField()),
            Value(0),
        )
    )


def _with_link_numerator(sessions):
    return (
        sessions.filter(subproject_links__isnull=False)
        .annotate(
            _weighted_numerator=ExpressionWrapper(
                _elapsed_microseconds() * F("subproject_links__allocation_bp"),
                output_field=BigIntegerField(),
            )
        )
    )


def _with_residual_numerator(sessions):
    return (
        _with_allocation_total(sessions)
        .annotate(
            _residual_bp=Case(
                When(_allocation_total=0, then=Value(BASIS_POINTS)),
                When(
                    _allocation_total__lt=BASIS_POINTS,
                    then=Value(BASIS_POINTS) - F("_allocation_total"),
                ),
                default=Value(0),
                output_field=IntegerField(),
            )
        )
        .filter(_residual_bp__gt=0)
        .annotate(
            _weighted_numerator=ExpressionWrapper(
                _elapsed_microseconds() * F("_residual_bp"),
                output_field=BigIntegerField(),
            )
        )
    )


def subproject_session_points(sessions_qs):
    """Return one weighted scatter point per session/subproject bucket."""

    sessions = _reanchor(sessions_qs)
    link_rows = list(
        _with_link_numerator(sessions)
        .annotate(series=F("subproject_links__subproject__name"))
        .values("pk", "end_time", "series", "_weighted_numerator")
    )
    rows_by_key = {
        (row["pk"], row["series"]): {
            "end_time": row["end_time"],
            "series": row["series"],
            "duration_numerator": row["_weighted_numerator"],
        }
        for row in link_rows
    }
    for row in _with_residual_numerator(sessions).values(
        "pk", "end_time", "_weighted_numerator"
    ):
        key = (row["pk"], NO_SUBPROJECT)
        if key in rows_by_key:
            rows_by_key[key]["duration_numerator"] += row[
                "_weighted_numerator"
            ]
        else:
            rows_by_key[key] = {
                "end_time": row["end_time"],
                "series": NO_SUBPROJECT,
                "duration_numerator": row["_weighted_numerator"],
            }

    rows = list(rows_by_key.values())
    for row in rows:
        row["duration_value"] = duration_from_numerator(
            row["duration_numerator"]
        )
    rows.sort(key=lambda row: row["series"])
    rows.sort(key=lambda row: row["end_time"], reverse=True)
    return rows


def subproject_daily_series(sessions_qs):
    """Return weighted UTC-day/subproject aggregates, including residuals."""

    sessions = _reanchor(sessions_qs)
    date_expression = TruncDate(
        "start_time", tzinfo=datetime_timezone.utc
    )
    link_rows = list(
        _with_link_numerator(sessions)
        .annotate(
            date=date_expression,
            series=F("subproject_links__subproject__name"),
        )
        .values("date", "series")
        .annotate(
            total_numerator=Cast(
                Sum("_weighted_numerator"), BigIntegerField()
            )
        )
    )
    rows_by_key = {(row["date"], row["series"]): row for row in link_rows}
    residual_rows = (
        _with_residual_numerator(sessions)
        .annotate(date=date_expression)
        .values("date")
        .annotate(
            total_numerator=Cast(
                Sum("_weighted_numerator"), BigIntegerField()
            )
        )
    )
    for residual in residual_rows:
        key = (residual["date"], NO_SUBPROJECT)
        if key in rows_by_key:
            rows_by_key[key]["total_numerator"] += residual[
                "total_numerator"
            ]
        else:
            rows_by_key[key] = {
                "date": residual["date"],
                "series": NO_SUBPROJECT,
                "total_numerator": residual["total_numerator"],
            }

    rows = list(rows_by_key.values())
    for row in rows:
        row["total"] = duration_from_numerator(row["total_numerator"])
    rows.sort(key=lambda row: (row["date"], row["series"]))
    return rows


def hierarchy_child_credit(sessions_qs):
    """Return weighted link credit by subproject ID, with no residual row."""

    sessions = _reanchor(sessions_qs)
    rows = list(
        _with_link_numerator(sessions)
        .annotate(subproject_id=F("subproject_links__subproject_id"))
        .values("subproject_id")
        .annotate(
            total_numerator=Cast(
                Sum("_weighted_numerator"), BigIntegerField()
            )
        )
        .order_by()
    )
    for row in rows:
        row["total"] = duration_from_numerator(row["total_numerator"])
    return rows


def report_attribution(sessions_qs):
    """Partition filtered sessions into per-project link and residual credit.

    Values stay as integer ``duration microseconds * basis points`` numerators
    until report views convert them to minutes.
    """

    projects = {}
    # A left join keeps unallocated sessions. Group the rows by session so
    # its duration counts once even when several children share the time.
    rows = (
        _reanchor(sessions_qs)
        .order_by("pk")
        .values_list(
            "pk", "project_id", "project__name", _elapsed_microseconds(),
            "subproject_links__subproject_id", "subproject_links__subproject__name",
            "subproject_links__allocation_bp",
        )
    )
    for _, links in groupby(rows.iterator(chunk_size=500), key=itemgetter(0)):
        first = next(links)
        _, project_id, name, elapsed, *_ = first
        if project_id not in projects:
            projects[project_id] = {
                "id": project_id,
                "name": name,
                "total_numerator": 0,
                "children": {},
                "residual_numerator": 0,
            }
        project = projects[project_id]
        project["total_numerator"] += elapsed * BASIS_POINTS
        remaining = BASIS_POINTS
        for _, _, _, _, child_id, child_name, allocation in chain((first,), links):
            if child_id is None:
                continue
            child = project["children"].setdefault(
                child_id, {"id": child_id, "name": child_name, "total_numerator": 0}
            )
            child["total_numerator"] += elapsed * allocation
            remaining -= allocation
        project["residual_numerator"] += elapsed * max(0, remaining)
    return projects
