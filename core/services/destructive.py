"""Atomic destructive mutations for projects and their related metadata."""

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404

from core.models import (
    Commitment,
    Context,
    Projects,
    Sessions,
    SessionSubproject,
    SubProjects,
    Tag,
)


class DestructiveOperationError(Exception):
    """A destructive mutation failed a user-correctable validation."""


class CommitmentTargetProtectedError(DestructiveOperationError):
    """A destructive mutation would remove a commitment's target."""


def _ensure_unprotected(*, kind, target):
    if Commitment.objects.filter(**{kind: target}).exists():
        raise CommitmentTargetProtectedError(
            f"A commitment targets {kind} '{target.name}'. "
            "Re-point or delete that commitment first."
        )


def _mark_commitments_dirty(user):
    # This slice intentionally chooses the conservative user-wide invalidation.
    Commitment.objects.filter(user=user).update(needs_recompute=True)


_KEEP = object()


class MergeChoiceRequired(DestructiveOperationError):
    """Two projects disagree on something only the user can settle."""

    def __init__(self, field, message):
        self.field = field
        super().__init__(message)


PLAN_FIELDS = ("due_date", "estimate_minutes", "metric_start", "metric_target")
METRIC_FIELDS = ("metric_name", "metric_unit", "metric_kind", "metric_start", "metric_target")


def _metric_signature(project, reading_count):
    """What a project's readings measure, or None with no metric and no readings."""
    if not project.metric_name and not reading_count:
        return None
    return (
        project.metric_name.strip().casefold(),
        project.metric_unit.strip().casefold(),
        project.metric_kind,
    )


def _describe_metric(project):
    if not project.metric_name:
        return f"'{project.name}' has readings but no metric"
    unit = f" {project.metric_unit}" if project.metric_unit else ""
    return f"'{project.name}' tracks {project.metric_name}{unit} ({project.metric_kind})"


def _unique_name(name, taken, suffix):
    if name not in taken:
        return name
    candidate = f"{name} ({suffix})"
    counter = 1
    while candidate in taken:
        candidate = f"{name} ({suffix}) {counter}"
        counter += 1
    return candidate


def project_merge_preview(project1, project2):
    """Everything a merge of the two would do, and what blocks or needs a choice.

    Shared by the preview endpoint and the merge itself, so what is shown is
    what happens.
    """
    readings = {
        project.pk: project.readings.count() for project in (project1, project2)
    }
    blockers = []
    for project in (project1, project2):
        if Commitment.objects.filter(project=project).exists():
            blockers.append(
                f"A commitment targets project '{project.name}'. "
                "Re-point or delete that commitment first."
            )
    signatures = [_metric_signature(p, readings[p.pk]) for p in (project1, project2)]
    if all(signatures) and signatures[0] != signatures[1]:
        blockers.append(
            f"{_describe_metric(project1)} and {_describe_metric(project2)}. "
            "Their readings can't be added together. Make both track the same "
            "number, or remove one project's metric and readings, then merge."
        )

    plan_conflicts = [
        field
        for field in PLAN_FIELDS
        if getattr(project1, field) is not None
        and getattr(project2, field) is not None
        and getattr(project1, field) != getattr(project2, field)
    ]
    taken = set()
    renamed = []
    for project in (project1, project2):
        for subproject in project.subprojects.order_by("name", "id"):
            new_name = _unique_name(subproject.name, taken, project.name)
            taken.add(new_name)
            if new_name != subproject.name:
                renamed.append(
                    {"project": project.name, "name": subproject.name, "new_name": new_name}
                )
    tags = sorted(
        {tag.name for project in (project1, project2) for tag in project.tags.all()},
        key=str.casefold,
    )
    return {
        "session_count": Sessions.objects.filter(
            project__in=(project1, project2)
        ).count(),
        "reading_count": sum(readings.values()),
        "subproject_count": len(taken),
        "renamed_subprojects": renamed,
        "tags": tags,
        "context_conflict": project1.context_id != project2.context_id,
        "plan_conflicts": plan_conflicts,
        "blockers": blockers,
    }


class DestructiveMutationService:
    """The single atomic write path for destructive project mutations."""

    @staticmethod
    @transaction.atomic
    def merge_projects(
        *, user, project1_name, project2_name, new_project_name,
        context=_KEEP, plan_source_id=None,
    ):
        """Merge two projects into a new one.

        ``context`` (a Context of the user's, or None) settles projects in
        different contexts. ``plan_source_id`` names the source whose due date,
        estimate and metric start/target win where both set different ones.
        Without them a disagreement raises MergeChoiceRequired. Metrics whose
        readings measure different things are refused outright.
        """
        if project1_name == project2_name:
            raise DestructiveOperationError("Cannot merge a project with itself")

        # Lock both sources in id order, so two merges of the same pair
        # can't deadlock on PostgreSQL.
        locked = {
            p.name: p
            for p in Projects.objects.select_for_update()
            .filter(user=user, name__in=(project1_name, project2_name))
            .order_by("pk")
        }
        if project1_name not in locked or project2_name not in locked:
            raise Http404("No Projects matches the given query.")
        project1, project2 = locked[project1_name], locked[project2_name]
        _ensure_unprotected(kind="project", target=project1)
        _ensure_unprotected(kind="project", target=project2)

        if Projects.objects.filter(user=user, name=new_project_name).exists():
            raise DestructiveOperationError(
                f'Project with name "{new_project_name}" already exists'
            )

        preview = project_merge_preview(project1, project2)
        if preview["blockers"]:
            raise DestructiveOperationError(" ".join(preview["blockers"]))
        if context is _KEEP:
            if preview["context_conflict"]:
                names = [
                    p.context.name if p.context_id else "no context"
                    for p in (project1, project2)
                ]
                raise MergeChoiceRequired(
                    "context_id",
                    f"The projects are in different contexts ({names[0]} and "
                    f"{names[1]}). Choose the merged project's context.",
                )
            context = project1.context
        if preview["plan_conflicts"]:
            if plan_source_id not in (project1.pk, project2.pk):
                raise MergeChoiceRequired(
                    "plan_source_id",
                    "The projects have different plans ("
                    + ", ".join(f.replace("_", " ") for f in preview["plan_conflicts"])
                    + "). Choose whose plan to keep.",
                )
        preferred, other = (
            (project2, project1) if plan_source_id == project2.pk else (project1, project2)
        )
        metric_owner = preferred if preferred.metric_name else other
        plan = {
            field: getattr(preferred, field)
            if getattr(preferred, field) is not None
            else getattr(other, field)
            for field in ("due_date", "estimate_minutes")
        }
        plan.update(
            {
                field: getattr(metric_owner, field)
                for field in ("metric_name", "metric_unit", "metric_kind")
            }
        )
        if metric_owner.metric_name:
            for field in ("metric_start", "metric_target"):
                values = [
                    getattr(p, field)
                    for p in (preferred, other)
                    if p.metric_name and getattr(p, field) is not None
                ]
                plan[field] = values[0] if values else None
        tags = list(project1.tags.all()) + list(project2.tags.all())

        merged_description = (
            f"Merged from '{project1.name}' and '{project2.name}'\n\n"
        )
        if project1.description:
            merged_description += (
                f"--- {project1.name} Description ---\n{project1.description}\n\n"
            )
        if project2.description:
            merged_description += (
                f"--- {project2.name} Description ---\n{project2.description}\n\n"
            )
        merged_description = merged_description.strip()

        merged_project = Projects.objects.create(
            user=user,
            name=new_project_name,
            start_date=min(project1.start_date, project2.start_date),
            last_updated=max(project1.last_updated, project2.last_updated),
            status="active",
            description=merged_description,
            context=context,
            **plan,
        )
        if context is None:
            # save() files a project without one under General; keep the choice.
            Projects.objects.filter(pk=merged_project.pk).update(context=None)
            merged_project.context = None
        merged_project.tags.set({tag.pk: tag for tag in tags}.values())

        project1.readings.update(project=merged_project)
        project2.readings.update(project=merged_project)

        for session in project1.sessions.all():
            session.project = merged_project
            session.version = (session.version or 1) + 1
            session.save(update_fields=["project", "version"])
        for session in project2.sessions.all():
            session.project = merged_project
            session.version = (session.version or 1) + 1
            session.save(update_fields=["project", "version"])

        project1_subprojects = list(project1.subprojects.all())
        project2_subprojects = list(project2.subprojects.all())
        existing_subproject_names = set()

        for subproject in project1_subprojects:
            original_name = subproject.name
            new_name = original_name
            if new_name in existing_subproject_names:
                new_name = f"{original_name} ({project1.name})"
                counter = 1
                while new_name in existing_subproject_names:
                    new_name = f"{original_name} ({project1.name}) {counter}"
                    counter += 1
            subproject.name = new_name
            subproject.parent_project = merged_project
            subproject.save(update_fields=["name", "parent_project"])
            existing_subproject_names.add(new_name)

        for subproject in project2_subprojects:
            original_name = subproject.name
            new_name = original_name
            if new_name in existing_subproject_names:
                new_name = f"{original_name} ({project2.name})"
                counter = 1
                while new_name in existing_subproject_names:
                    new_name = f"{original_name} ({project2.name}) {counter}"
                    counter += 1
            subproject.name = new_name
            subproject.parent_project = merged_project
            subproject.save(update_fields=["name", "parent_project"])
            existing_subproject_names.add(new_name)

        project1.delete()
        project2.delete()
        _mark_commitments_dirty(user)
        return merged_project, project1_subprojects + project2_subprojects

    @staticmethod
    @transaction.atomic
    def merge_subprojects(*, user, project_id, name1, name2, new_name):
        if name1 == name2:
            raise DestructiveOperationError("Cannot merge a subproject with itself")

        parent_project = get_object_or_404(Projects, id=project_id, user=user)
        subproject1 = get_object_or_404(
            SubProjects,
            name=name1,
            parent_project=parent_project,
            user=user,
        )
        subproject2 = get_object_or_404(
            SubProjects,
            name=name2,
            parent_project=parent_project,
            user=user,
        )
        _ensure_unprotected(kind="subproject", target=subproject1)
        _ensure_unprotected(kind="subproject", target=subproject2)

        if SubProjects.objects.filter(
            user=user, name=new_name, parent_project=parent_project
        ).exists():
            raise DestructiveOperationError(
                f'Subproject with name "{new_name}" already exists in this project'
            )

        source_ids = {subproject1.pk, subproject2.pk}
        # Postgres rejects FOR UPDATE with DISTINCT, so collect the ids first
        # and lock by pk. Safe: everything runs in this one transaction.
        affected_ids = list(
            Sessions.objects.filter(
                Q(subproject_links__subproject=subproject1)
                | Q(subproject_links__subproject=subproject2)
            )
            .values_list("pk", flat=True)
            .distinct()
        )
        affected_sessions = list(
            Sessions.objects.select_for_update()
            .filter(pk__in=affected_ids)
            .prefetch_related("subproject_links__subproject")
            .order_by("id")
        )
        offending_session_ids = []
        for session in affected_sessions:
            links = list(session.subproject_links.all())
            allocation_total = sum(link.allocation_bp for link in links)
            merged_bp = sum(
                link.allocation_bp
                for link in links
                if link.subproject_id in source_ids
            )
            invalid_links = any(
                not 1 <= link.allocation_bp <= 10000
                or link.subproject.user_id != session.user_id
                or link.subproject.parent_project_id != session.project_id
                for link in links
            )
            if invalid_links or allocation_total > 10000 or merged_bp > 10000:
                offending_session_ids.append(session.pk)
        if offending_session_ids:
            ids = ", ".join(map(str, offending_session_ids))
            raise DestructiveOperationError(
                f"Cannot merge subprojects; invalid partitioned allocations in sessions: {ids}"
            )

        merged_description = f"Merged from '{name1}' and '{name2}'\n\n"
        if subproject1.description:
            merged_description += (
                f"--- {name1} Description ---\n{subproject1.description}\n\n"
            )
        if subproject2.description:
            merged_description += (
                f"--- {name2} Description ---\n{subproject2.description}\n\n"
            )
        merged_description = merged_description.strip()

        merged_subproject = SubProjects.objects.create(
            user=user,
            name=new_name,
            parent_project=parent_project,
            start_date=min(subproject1.start_date, subproject2.start_date),
            last_updated=max(
                subproject1.last_updated, subproject2.last_updated
            ),
            description=merged_description,
            completed_at=max(subproject1.completed_at, subproject2.completed_at) if subproject1.completed_at and subproject2.completed_at else None,
        )

        for session in affected_sessions:
            links = list(session.subproject_links.all())
            retained = [
                (link.subproject, link.allocation_bp)
                for link in links
                if link.subproject_id not in source_ids
            ]
            merged_bp = sum(
                link.allocation_bp
                for link in links
                if link.subproject_id in source_ids
            )
            allocations = [*retained, (merged_subproject, merged_bp)]
            SessionSubproject.objects.filter(session=session).delete()
            SessionSubproject.objects.bulk_create(
                [
                    SessionSubproject(
                        session=session,
                        subproject=subproject,
                        allocation_bp=allocation_bp,
                    )
                    for subproject, allocation_bp in allocations
                ]
            )
            session.version = (session.version or 1) + 1
            session.save(update_fields=["version"])

        subproject1.delete()
        subproject2.delete()
        _mark_commitments_dirty(user)
        return merged_subproject

    @staticmethod
    @transaction.atomic
    def rename_project(*, user, project_name, new_name):
        project = get_object_or_404(Projects, name=project_name, user=user)
        if (
            Projects.objects.filter(user=user, name=new_name)
            .exclude(pk=project.pk)
            .exists()
        ):
            raise DestructiveOperationError("Project name already exists")
        project.name = new_name
        project.save(update_fields=["name"])
        _mark_commitments_dirty(user)
        return project

    @staticmethod
    @transaction.atomic
    def rename_subproject(*, user, project_name, subproject_name, new_name):
        project = get_object_or_404(Projects, name=project_name, user=user)
        subproject = get_object_or_404(
            SubProjects,
            parent_project=project,
            user=user,
            name=subproject_name,
        )
        if (
            SubProjects.objects.filter(
                user=user, parent_project=project, name=new_name
            )
            .exclude(pk=subproject.pk)
            .exists()
        ):
            raise DestructiveOperationError("Subproject name already exists")
        subproject.name = new_name
        subproject.save(update_fields=["name"])
        _mark_commitments_dirty(user)
        return subproject

    @staticmethod
    @transaction.atomic
    def delete_project(*, user, project_name):
        project = get_object_or_404(Projects, name=project_name, user=user)
        _ensure_unprotected(kind="project", target=project)
        project.delete()
        _mark_commitments_dirty(user)

    @staticmethod
    @transaction.atomic
    def delete_subproject(*, user, project_name, subproject_name):
        subproject = get_object_or_404(
            SubProjects,
            name=subproject_name,
            parent_project__name=project_name,
            user=user,
        )
        _ensure_unprotected(kind="subproject", target=subproject)
        subproject.delete()
        _mark_commitments_dirty(user)

    @staticmethod
    @transaction.atomic
    def delete_context(*, user, context_name):
        context = get_object_or_404(Context, user=user, name=context_name)
        _ensure_unprotected(kind="context", target=context)
        context.delete()
        _mark_commitments_dirty(user)

    @staticmethod
    @transaction.atomic
    def delete_tag(*, user, tag_name):
        tag = get_object_or_404(Tag, user=user, name=tag_name)
        _ensure_unprotected(kind="tag", target=tag)
        tag.delete()
        _mark_commitments_dirty(user)
