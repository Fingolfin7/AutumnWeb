from datetime import date, datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.test import TestCase
from freezegun import freeze_time

from core.commitments import (
    calculate_commitment_streak,
    current_balance,
    get_commitment_evaluation,
    recompute_commitment,
)
from core.models import (
    CommitmentAdjustment,
    CommitmentRevision,
    Context,
    Projects,
    SubProjects,
    Tag,
)
from core.services import (
    CommitmentEditService,
    CommitmentRestartRequired,
    SessionMutationService,
)


UTC = dt_timezone.utc


class CommitmentRevisionServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="revision-user")

    def project(self, name):
        return Projects.objects.create(user=self.user, name=name)

    def create_commitment(self, project, **overrides):
        definition = {
            "aggregation_type": "project",
            "project": project,
            "commitment_type": "time",
            "period": "daily",
            "start_date": date(2026, 1, 1),
            "target": 60,
            "banking_enabled": True,
            "max_balance": 600,
            "min_balance": -600,
        }
        definition.update(overrides)
        return CommitmentEditService.create(self.user, definition)

    def session(self, project, start, end):
        return SessionMutationService.create_session(
            user=self.user,
            project=project,
            start_time=start,
            end_time=end,
        )

    @freeze_time("2026-01-01 12:00:00+00:00")
    def test_edits_coalesce_and_replay_resolves_revision_per_period(self):
        project = self.project("Coalesce")
        commitment = self.create_commitment(project)
        self.session(
            project,
            datetime(2026, 1, 1, 13, tzinfo=UTC),
            datetime(2026, 1, 1, 15, tzinfo=UTC),
        )

        CommitmentEditService.edit(
            commitment.pk, user=self.user, changes={"target": 100}
        )
        CommitmentEditService.edit(
            commitment.pk, user=self.user, changes={"target": 30}
        )

        pending = commitment.revisions.get(status=CommitmentRevision.STATUS_PENDING)
        self.assertEqual(pending.target_value, 30)
        self.assertEqual(
            pending.effective_from_instant,
            datetime(2026, 1, 1, 23, tzinfo=UTC),
        )
        commitment.refresh_from_db()
        self.assertEqual((commitment.target, commitment.version), (60, 3))

        with freeze_time("2026-01-03 12:00:00+00:00"):
            recompute_commitment(commitment)

        rows = list(commitment.period_rows.order_by("period_start"))
        self.assertEqual(
            [row.revision.target_value for row in rows],
            [60, 30],
        )
        self.assertEqual([row.balance_out for row in rows], [60, 30])
        commitment.refresh_from_db()
        self.assertEqual(commitment.target, 30)
        self.assertFalse(commitment.revisions.filter(status="pending").exists())

    @freeze_time("2026-01-01 12:00:00+00:00")
    def test_a_raised_target_keeps_the_streak_already_earned(self):
        project = self.project("Raised")
        commitment = self.create_commitment(project, target=30, banking_enabled=False)
        CommitmentEditService.edit(commitment.pk, user=self.user, changes={"target": 90})
        for day, hours in ((1, 1), (2, 2)):
            start = datetime(2026, 1, day, 13, tzinfo=UTC)
            self.session(project, start, start + timedelta(hours=hours))

        with freeze_time("2026-01-03 12:00:00+00:00"):
            recompute_commitment(commitment)
            streak = calculate_commitment_streak(commitment)

        self.assertEqual(streak["current_streak"], 2)
        self.assertEqual([period["target"] for period in streak["periods"]], [30, 90, 90])

    @freeze_time("2026-01-01 12:00:00+00:00")
    def test_queued_filters_outlive_what_they_name(self):
        area = Context.objects.create(user=self.user, name="Area")
        kept = Projects.objects.create(user=self.user, name="Kept", context=area)
        excluded = Projects.objects.create(user=self.user, name="Excluded", context=area)
        doomed = {
            "projects": Projects.objects.create(user=self.user, name="Doomed", context=area),
            "subprojects": SubProjects.objects.create(user=self.user, name="Doomed", parent_project=kept),
            "contexts": Context.objects.create(user=self.user, name="Doomed"),
            "tags": Tag.objects.create(user=self.user, name="Doomed"),
        }
        commitment = self.create_commitment(None, aggregation_type="context", context=area)
        CommitmentEditService.edit(
            commitment.pk,
            user=self.user,
            changes={
                f"{mode}_{kind}": [item]
                for kind, item in doomed.items()
                for mode in ("include", "exclude")
            }
            | {"exclude_projects": [excluded, doomed["projects"]]},
        )
        for item in doomed.values():
            item.delete()

        with freeze_time("2026-01-02 12:00:00+00:00"):
            self.session(
                kept,
                datetime(2026, 1, 2, 9, tzinfo=UTC),
                datetime(2026, 1, 2, 11, tzinfo=UTC),
            )
            evaluation = get_commitment_evaluation(commitment)
            commitment.refresh_from_db()
            streak = calculate_commitment_streak(commitment)

        self.assertEqual(list(commitment.exclude_projects.all()), [excluded])
        self.assertFalse(commitment.include_projects.exists())
        # The emptied include filters match nothing, not everything.
        self.assertEqual(evaluation["actual"], 0)
        self.assertEqual(streak["periods"][-1]["actual"], 0)

    @freeze_time("2026-01-01 12:00:00+00:00")
    def test_restart_keep_and_reset_preserve_history_and_discard_partial(self):
        keep_project = self.project("Keep")
        keep = self.create_commitment(keep_project)
        self.session(
            keep_project,
            datetime(2026, 1, 1, 13, tzinfo=UTC),
            datetime(2026, 1, 1, 15, tzinfo=UTC),
        )
        with freeze_time("2026-01-02 12:00:00+00:00"):
            recompute_commitment(keep)
            CommitmentEditService.edit(
                keep.pk, user=self.user, changes={"target": 30}
            )
        with freeze_time("2026-01-02 13:00:00+00:00"):
            CommitmentAdjustment.objects.create(
                commitment=keep,
                seq=1,
                kind=CommitmentAdjustment.KIND_MANUAL,
                amount=17,
                effective_at=datetime(2026, 1, 2, 12, 30, tzinfo=UTC),
            )
            CommitmentEditService.restart(
                keep.pk, user=self.user, keep_balance=True, changes={}
            )

        keep.refresh_from_db()
        carry = keep.adjustments.get(kind=CommitmentAdjustment.KIND_RESTART_CARRY)
        self.assertEqual(carry.amount, 77)
        self.assertFalse(keep.revisions.filter(status="pending").exists())
        self.assertEqual(keep.period_rows.filter(generation=1).count(), 1)
        self.assertFalse(keep.period_rows.filter(generation=2).exists())
        with freeze_time("2026-01-03 12:00:00+00:00"):
            recompute_commitment(keep)
        new_keep_row = keep.period_rows.get(generation=2)
        self.assertEqual((new_keep_row.carryover_in, new_keep_row.balance_out), (77, 17))

        reset_project = self.project("Reset")
        reset = self.create_commitment(reset_project)
        self.session(
            reset_project,
            datetime(2026, 1, 1, 13, tzinfo=UTC),
            datetime(2026, 1, 1, 15, tzinfo=UTC),
        )
        with freeze_time("2026-01-02 12:00:00+00:00"):
            recompute_commitment(reset)
        with freeze_time("2026-01-02 13:00:00+00:00"):
            CommitmentEditService.restart(
                reset.pk, user=self.user, keep_balance=False, changes={}
            )
        self.assertFalse(
            reset.adjustments.filter(
                kind=CommitmentAdjustment.KIND_RESTART_CARRY
            ).exists()
        )
        self.assertEqual(reset.period_rows.filter(generation=1).count(), 1)
        with freeze_time("2026-01-03 12:00:00+00:00"):
            recompute_commitment(reset)
        new_reset_row = reset.period_rows.get(generation=2)
        self.assertEqual((new_reset_row.carryover_in, new_reset_row.balance_out), (0, -60))

    @freeze_time("2026-01-05 12:00:00+00:00")
    def test_cadence_restart_uses_new_local_date_and_keeps_old_rows(self):
        project = self.project("Cadence")
        commitment = self.create_commitment(project, period="weekly")
        first_generation = commitment.period_rows.filter(generation=1).values_list(
            "period_start", "period_end", "balance_out"
        )
        with freeze_time("2026-01-12 12:00:00+00:00"):
            recompute_commitment(commitment)
            old_rows = list(first_generation.all())
            CommitmentEditService.restart(
                commitment.pk,
                user=self.user,
                keep_balance=False,
                changes={"period": "daily"},
            )
        with freeze_time("2026-01-13 12:00:00+00:00"):
            recompute_commitment(commitment)

        commitment.refresh_from_db()
        new_row = commitment.period_rows.get(generation=2)
        self.assertEqual(commitment.period, "daily")
        self.assertEqual(
            new_row.period_start.astimezone(ZoneInfo("Europe/Prague")).date(),
            date(2026, 1, 12),
        )
        self.assertEqual(list(first_generation.all()), old_rows)

    @freeze_time("2026-01-01 12:00:00+00:00")
    def test_timezone_restart_controls_boundary_derivation(self):
        project = self.project("Timezone")
        commitment = self.create_commitment(project)
        with freeze_time("2026-01-01 23:30:00+00:00"):
            CommitmentEditService.restart(
                commitment.pk,
                user=self.user,
                keep_balance=False,
                changes={"timezone": "America/New_York"},
            )
        with freeze_time("2026-01-02 06:00:00+00:00"):
            recompute_commitment(commitment)

        row = commitment.period_rows.get(generation=2)
        self.assertEqual(row.revision.timezone, "America/New_York")
        self.assertEqual(row.period_start, datetime(2026, 1, 1, 5, tzinfo=UTC))
        self.assertEqual(row.period_end, datetime(2026, 1, 2, 5, tzinfo=UTC))

    @freeze_time("2026-01-01 12:00:00+00:00")
    def test_deactivate_freezes_and_reactivation_requires_restart(self):
        project = self.project("Freeze")
        commitment = self.create_commitment(project)
        with freeze_time("2026-01-02 12:00:00+00:00"):
            recompute_commitment(commitment)
            commitment.refresh_from_db()
            frozen_balance = current_balance(commitment)
            frozen_count = commitment.period_rows.count()
            CommitmentEditService.edit(
                commitment.pk, user=self.user, changes={"active": False}
            )

        with freeze_time("2026-01-05 12:00:00+00:00"):
            recompute_commitment(commitment)
            with self.assertRaises(CommitmentRestartRequired):
                CommitmentEditService.edit(
                    commitment.pk, user=self.user, changes={"active": True}
                )
            CommitmentEditService.restart(
                commitment.pk,
                user=self.user,
                keep_balance=True,
                changes={"active": True},
            )

        commitment.refresh_from_db()
        self.assertEqual(commitment.period_rows.filter(generation=1).count(), frozen_count)
        self.assertEqual(current_balance(commitment), frozen_balance)
        self.assertTrue(commitment.active)
        self.assertEqual(commitment.generation, 2)
        self.assertEqual(commitment.version, 3)
        self.assertEqual(
            commitment.ledger_start_at, datetime(2026, 1, 5, 12, tzinfo=UTC)
        )
        self.assertTrue(commitment.needs_recompute)
