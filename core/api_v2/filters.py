from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from uuid import UUID

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from core.models import Context, Projects, Sessions, SubProjects, Tag
from core.search import rank_sessions, search_sessions
from core.services.semantic_search import parse_similarity


@dataclass(frozen=True)
class SessionFilterSpec:
    ids: frozenset[int] | None = None
    project_ids: frozenset[int] | None = None
    subproject_ids: frozenset[int] | None = None
    context_ids: frozenset[int] | None = None
    tag_ids: frozenset[int] | None = None
    exclude_project_ids: frozenset[int] | None = None
    exclude_subproject_ids: frozenset[int] | None = None
    exclude_tag_ids: frozenset[int] | None = None
    start_date: date | None = None
    end_date: date | None = None
    active: bool | None = None
    note_snippet: str | None = None
    uuid: UUID | None = None
    search: str | None = None
    related: bool = False
    similarity: float | None = None

    @classmethod
    def from_query_params(cls, qp, user):
        errors = {}
        id_fields = {
            "ids": Sessions,
            "project_ids": Projects,
            "subproject_ids": SubProjects,
            "context_ids": Context,
            "tag_ids": Tag,
            "exclude_project_ids": Projects,
            "exclude_subproject_ids": SubProjects,
            "exclude_tag_ids": Tag,
        }
        values = {}
        requested_ids = {}
        for field_name, model in id_fields.items():
            raw_value = qp.get(field_name)
            if not raw_value:
                continue
            try:
                ids = frozenset(int(part) for part in raw_value.split(","))
                if any(value <= 0 for value in ids):
                    raise ValueError
            except ValueError:
                errors[field_name] = ["Enter comma-separated positive integer IDs."]
                continue
            values[field_name] = ids
            requested_ids.setdefault(model, set()).update(ids)

        # Include and exclude filters often target the same model, so each
        # model's IDs are checked in one ownership query.
        owned_ids = {
            model: set(
                model.objects.filter(user=user, id__in=ids).values_list("id", flat=True)
            )
            for model, ids in requested_ids.items()
        }
        for field_name, ids in values.items():
            if not ids <= owned_ids[id_fields[field_name]]:
                errors[field_name] = ["One or more IDs do not belong to this user."]

        for field_name in ("start_date", "end_date"):
            raw_value = qp.get(field_name)
            if not raw_value:
                continue
            try:
                values[field_name] = datetime.strptime(raw_value, "%Y-%m-%d").date()
            except ValueError:
                errors[field_name] = ["Enter a date in YYYY-MM-DD format."]

        for field_name in ("active", "related"):
            raw_value = qp.get(field_name, "").lower()
            if raw_value in ("true", "false"):
                values[field_name] = raw_value == "true"
            elif raw_value:
                errors[field_name] = ["Enter true or false."]

        values["note_snippet"] = qp.get("note_snippet") or None
        values["search"] = qp.get("search", "").strip() or None

        try:
            values["similarity"] = parse_similarity(qp.get("similarity"))
        except ValueError:
            errors["similarity"] = ["Enter a number from 0.25 to 0.60."]

        if qp.get("uuid"):
            try:
                values["uuid"] = UUID(qp["uuid"])
            except ValueError:
                errors["uuid"] = ["Enter a valid UUID."]

        if (
            values.get("start_date") is not None
            and values.get("end_date") is not None
            and values["end_date"] < values["start_date"]
        ):
            errors["end_date"] = ["End date must be on or after start date."]

        if errors:
            raise ValidationError(errors)
        return cls(**values)

    def apply(self, queryset, *, user=None, outcome=None):
        """Narrow ``queryset``; ``user`` is needed only for related=true."""
        queryset = self._filter(queryset)
        # Last: related matches are drawn from what the other filters left.
        if self.search is not None:
            queryset = search_sessions(
                queryset,
                self.search,
                user=user,
                related=self.related,
                cutoff=self.similarity,
                outcome=outcome,
            )
        return queryset

    def rank(self, queryset, *, user, outcome, related=None, best=False):
        """The core.search.SessionSearch of these filters and ``search``."""
        return rank_sessions(
            self._filter(queryset),
            self.search,
            user=user,
            related=self.related if related is None else related,
            cutoff=self.similarity,
            outcome=outcome,
            best=best,
        )

    def _filter(self, queryset):
        """Every filter but ``search``."""
        if self.ids is not None:
            queryset = queryset.filter(pk__in=self.ids)
        if self.project_ids is not None:
            queryset = queryset.filter(project_id__in=self.project_ids)
        if self.subproject_ids is not None:
            queryset = queryset.filter(subprojects__id__in=self.subproject_ids)
        if self.context_ids is not None:
            queryset = queryset.filter(project__context_id__in=self.context_ids)
        if self.tag_ids is not None:
            queryset = queryset.filter(project__tags__id__in=self.tag_ids)
        if self.exclude_project_ids is not None:
            queryset = queryset.exclude(project_id__in=self.exclude_project_ids)
        if self.exclude_subproject_ids is not None:
            queryset = queryset.exclude(subprojects__id__in=self.exclude_subproject_ids)
        if self.exclude_tag_ids is not None:
            queryset = queryset.exclude(project__tags__id__in=self.exclude_tag_ids)
        if self.active is not None:
            queryset = queryset.filter(end_time__isnull=self.active)
        if self.note_snippet is not None:
            queryset = queryset.filter(note__icontains=self.note_snippet)
        if self.uuid is not None:
            queryset = queryset.filter(uuid=self.uuid)

        current_timezone = timezone.get_current_timezone()
        if self.start_date is not None:
            start = timezone.make_aware(
                datetime.combine(self.start_date, time.min),
                current_timezone,
            )
            queryset = queryset.filter(end_time__gte=start)
        if self.end_date is not None:
            end = timezone.make_aware(
                datetime.combine(self.end_date + timedelta(days=1), time.min),
                current_timezone,
            )
            queryset = queryset.filter(end_time__lt=end)

        if any(
            value is not None
            for value in (
                self.subproject_ids,
                self.tag_ids,
                self.exclude_subproject_ids,
                self.exclude_tag_ids,
            )
        ):
            queryset = queryset.distinct()
        return queryset
