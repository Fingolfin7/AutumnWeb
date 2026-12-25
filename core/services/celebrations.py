"""Messages for a timer stop or project edit that crossed a line worth marking.

Only the transition itself counts, so an ordinary page load or save never
celebrates.
"""

from core.commitments import (
    commitment_applies_to_project,
    get_commitment_evaluation,
)
from core.models import Commitment, Sessions
from core.services.project_health import duration
from core.totals import derived_project_totals


TRACKED_TIME_MILESTONES = (10 * 60, 25 * 60, 50 * 60, 100 * 60, 250 * 60)  # Minutes.


def _total_minutes(user, project_id):
    return derived_project_totals(user, [project_id])[project_id]


def crossed_tracked_time_milestone(before_minutes, after_minutes):
    """Return the largest threshold crossed by a single completed session."""
    return max(
        (
            threshold
            for threshold in TRACKED_TIME_MILESTONES
            if before_minutes < threshold <= after_minutes
        ),
        default=None,
    )


def is_completion_transition(previous_status, next_status) -> bool:
    """Whether an edit moved a live project into its completed state."""
    return previous_status in {"active", "paused"} and next_status == "complete"


def _commitment_percentages(user, project, reference_instant):
    """Each active commitment covering the project with its percentage, by ID."""
    commitments = (
        Commitment.objects.filter(user=user, active=True)
        .select_related("project", "subproject", "context", "tag")
        .order_by("pk")
    )
    return {
        commitment.pk: (
            commitment,
            get_commitment_evaluation(commitment, reference_instant)["percentage"],
        )
        for commitment in commitments
        if commitment_applies_to_project(commitment, project)
    }


def _newly_met_commitment(before, after):
    """Return the first commitment that crossed 100% between two snapshots."""
    for commitment_id, (commitment, percentage) in after.items():
        if commitment_id in before and before[commitment_id][1] < 100 <= percentage:
            return commitment
    return None


def capture_timer_stop_progress(user, timer, *, reference_instant):
    return {
        "total_minutes": _total_minutes(user, timer.project_id),
        "commitments": _commitment_percentages(
            user, timer.project, reference_instant
        ),
    }


def timer_stop_celebration(user, timer, before, *, reference_instant):
    after = capture_timer_stop_progress(
        user, timer, reference_instant=reference_instant
    )
    newly_met = _newly_met_commitment(before["commitments"], after["commitments"])
    if newly_met is not None:
        return {
            "kind": "progress",
            "message": f"Stopped timer — commitment met: {newly_met.target_name}.",
        }
    milestone = crossed_tracked_time_milestone(
        before["total_minutes"], after["total_minutes"]
    )
    if milestone is not None:
        return {
            "kind": "progress",
            "message": (
                f"Stopped timer — {timer.project.name} reached "
                f"{duration(milestone)} tracked."
            ),
        }
    return None


def project_completion_celebration(user, project):
    session_count = Sessions.objects.filter(
        user=user, project_id=project.pk, end_time__isnull=False
    ).count()
    if not session_count:
        return {"kind": "completion", "message": "Project complete — no sessions logged yet."}
    session_word = "session" if session_count == 1 else "sessions"
    return {
        "kind": "completion",
        "message": (
            f"Project complete — {duration(_total_minutes(user, project.pk))} "
            f"tracked across {session_count} {session_word}."
        ),
    }
