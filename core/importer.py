"""Shared project/session JSON import implementation."""

from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from .models import Commitment, Projects, Sessions, SubProjects, status_choices
from .services import DestructiveMutationService, SessionMutationService
from .totals import derived_project_last_updated, derived_project_totals
from .importer2 import import_format2
from .utils import (
    apply_context_and_tags_to_project,
    session_exists,
    sessions_get_earliest_latest,
)


def _aware(text, fmt="%m-%d-%Y"):
    return timezone.make_aware(datetime.strptime(text, fmt))


def _in_transaction(steps):
    """Run ``steps`` in one transaction, then yield the messages it produced.

    Nothing is yielded while the transaction is open, so a browser that reads
    slowly or disconnects can't hold it or roll it back.
    """
    messages = []
    try:
        with transaction.atomic():
            for message in steps:
                messages.append(message)
    finally:
        yield from messages


def _iter_import_project(
    user,
    project_name,
    project_data,
    summary,
    *,
    force,
    merge,
    tolerance,
    verbose,
    autumn_import,
    import_into_context,
):
    project = Projects.objects.filter(name=project_name, user=user).first()

    if project:
        if force:
            yield (
                f"Force option enabled - deleting existing project '{project_name}'"
            )
            DestructiveMutationService.delete_project(
                user=user, project_name=project_name
            )
            project = None
        elif merge:
            summary["projects_updated"] += 1
            if verbose:
                yield (
                    f"Merging new sessions and subprojects into '{project_name}'..."
                )
        else:
            summary["skipped"].append(project_name)
            yield (f"Skipping existing project: {project_name}")
            return

    is_new = project is None
    if is_new:
        project = Projects.objects.create(
            user=user,
            name=project_name,
            start_date=_aware(project_data["Start Date"]),
            last_updated=_aware(project_data["Last Updated"]),
            description=project_data.get("Description", ""),
            context=import_into_context,
        )
        summary["projects_created"] += 1

        if "Status" in project_data:  # Older exports lack it.
            if project_data["Status"] not in [value for value, _ in status_choices]:
                raise ValueError(f"Invalid status: {project_data['Status']}")
            project.status = project_data["Status"]
            project.save(update_fields=["status"])

    # If importing into a context, don't let the file override it.
    if import_into_context is not None:
        sanitized_project_data = dict(project_data)
        sanitized_project_data.pop("Context", None)
    else:
        sanitized_project_data = project_data

    apply_context_and_tags_to_project(
        user=user,
        project=project,
        project_data=sanitized_project_data,
        merge=not is_new,
    )

    if merge and import_into_context is not None:
        project.context = import_into_context
        project.save(update_fields=["context"])

    total_subprojects = len(project_data["Sub Projects"])
    project_latest_activity = derived_project_last_updated(
        user, [project.pk]
    )[project.pk]

    if verbose and total_subprojects > 0:
        yield (f"Processing {total_subprojects} subprojects for {project_name}")

    for subproject_name, subproject_data in project_data["Sub Projects"].items():
        if autumn_import:
            # The CLI's own files hold only each subproject's total time.
            defaults = {
                "start_date": project.start_date,
                "last_updated": project_latest_activity,
                "description": "",
            }
        else:
            defaults = {
                "start_date": _aware(subproject_data["Start Date"]),
                "last_updated": _aware(subproject_data["Last Updated"]),
                "description": subproject_data.get("Description", ""),
            }
        _, created = SubProjects.objects.get_or_create(
            user=user,
            name=subproject_name.lower(),
            parent_project=project,
            defaults=defaults,
        )

        if created and verbose:
            yield (
                f"Created new subproject '{subproject_name}' under project "
                f"'{project_name}'"
            )

    total_sessions = len(project_data["Session History"])
    yield (f"Processing {total_sessions} sessions for {project_name}")

    for session_data in project_data["Session History"]:
        start_time = _aware(
            f"{session_data['Date']} {session_data['Start Time']}", "%m-%d-%Y %H:%M:%S"
        )
        end_time = _aware(
            f"{session_data['Date']} {session_data['End Time']}", "%m-%d-%Y %H:%M:%S"
        )

        subproject_names = [
            name.lower() for name in session_data["Sub-Projects"]
        ]
        note = session_data["Note"]

        if end_time < start_time:
            start_time -= timedelta(days=1)

        if session_exists(
            user,
            project,
            start_time,
            end_time,
            subproject_names,
            time_tolerance=timedelta(minutes=tolerance),
        ):
            continue

        if verbose:
            yield (
                f"Importing session on {session_data['Date']} from "
                f"{session_data['Start Time']} to {session_data['End Time']}..."
            )

        session_subprojects = []
        for subproject_name in subproject_names:
            try:
                session_subprojects.append(
                    SubProjects.objects.get(
                        user=user, name=subproject_name, parent_project=project
                    )
                )
            except SubProjects.DoesNotExist:
                yield (
                    f"Warning: Subproject not found: {subproject_name}. Subproject "
                    f"will not be added to session."
                )
        SessionMutationService.create_session(
            user=user,
            project=project,
            start_time=start_time,
            end_time=end_time,
            note=note,
            subprojects=session_subprojects,
        )
        summary["sessions_imported"] += 1

    yield ("\n\n")

    sessions = Sessions.objects.filter(project=project, user=user)
    earliest_start, latest_end = sessions_get_earliest_latest(sessions)

    if merge and earliest_start and latest_end:
        project.start_date = earliest_start
        project.save(update_fields=["start_date"])

        for subproject in project.subprojects.all():
            earliest_start, _ = sessions_get_earliest_latest(
                subproject.sessions.all()
            )
            subproject.start_date = earliest_start or project.start_date
            subproject.save(update_fields=["start_date"])

    # Imports may also change project/context metadata without writing a
    # session, so conservatively invalidate every commitment for the user.
    Commitment.objects.filter(user=user).update(needs_recompute=True)

    if not merge:
        tally = derived_project_totals(user, [project.pk])[project.pk]
        mismatch = abs(tally - project_data["Total Time"])
        if mismatch > tolerance:
            raise ValueError(
                f"Total time mismatch for project '{project_name}': "
                f"expected {project_data['Total Time']}, got {tally}. "
                f"Mismatch: {mismatch}"
            )


def _iter_import_format1(user, data, **options):
    summary = {
        "projects_created": 0,
        "projects_updated": 0,
        "sessions_imported": 0,
        "skipped": [],
    }

    for idx, (project_name, project_data) in enumerate(data.items(), 1):
        yield (f"Processing project {idx}/{len(data)}: {project_name}")
        yield from _in_transaction(
            _iter_import_project(user, project_name, project_data, summary, **options)
        )

    if summary["skipped"]:
        yield (f"Import completed with skipped projects: {', '.join(summary['skipped'])}")
    else:
        yield ("Import completed successfully!")

    return summary


def iter_import(
    user,
    data: dict,
    *,
    force=False,
    merge=False,
    tolerance=2,
    verbose=False,
    autumn_import=False,
    import_into_context=None,
):
    """Import an export of either format for ``user``.

    Yields the progress messages the import page shows and returns the summary
    dict (``StopIteration.value``, or use ``run_import``). Raises on a bad file;
    the format-1 projects before the failing one stay imported.
    """
    if isinstance(data, dict) and data.get("format") == 2:
        yield "Validating format-2 import batch"
        summary = import_format2(
            user,
            data,
            force=force,
            import_into_context=import_into_context,
        )
        yield "Import completed successfully!"
        return summary
    return (
        yield from _iter_import_format1(
            user,
            data,
            force=force,
            merge=merge,
            tolerance=tolerance,
            verbose=verbose,
            autumn_import=autumn_import,
            import_into_context=import_into_context,
        )
    )


def run_import(user, data: dict, **options) -> dict:
    """Run ``iter_import`` without its messages and return the summary."""
    messages = iter_import(user, data, **options)
    while True:
        try:
            next(messages)
        except StopIteration as stop:
            return stop.value
