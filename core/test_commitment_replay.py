from datetime import date, datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from freezegun import freeze_time
from rest_framework.test import APIClient

from core.commitments import (
    current_balance,
    mutation_affects_ledger,
    reconcile_commitment,
    recompute_commitment,
    snapshot_commitment_definition,
)
from core.models import (
    Commitment,
    CommitmentAdjustment,
    CommitmentRevision,
    Projects,
)
from core.services import SessionMutationService


UTC = dt_timezone.utc
PRAGUE = ZoneInfo("Europe/Prague")


class CommitmentReplayTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="ledger-user")
        self.project = Projects.objects.create(user=self.user, name="Ledger")

    def commitment(self, **overrides):
        fields = {
            "user": self.user,
            "project": self.project,
            "aggregation_type": "project",
            "commitment_type": "time",
            "period": "daily",
            "start_date": timezone.localdate(),
            "target": 100,
            "max_balance": 600,
            "min_balance": -600,
            "banking_enabled": True,
        }
        fields.update(overrides)
        return Commitment.objects.create(**fields)

    def session(self, start, end):
        return SessionMutationService.create_session(
            user=self.user,
            project=self.project,
            start_time=start,
            end_time=end,
        )

    @freeze_time("2025-01-01 12:00:00+00:00")
    def test_clamp_then_truncate_path_and_v1_balance(self):
        commitment = self.commitment(target=500, start_date=date(2025, 1, 1))
        self.session(
            datetime(2024, 12, 31, tzinfo=UTC),
            datetime(2025, 1, 1, 1, tzinfo=UTC),
        )

        with freeze_time("2025-01-02 12:00:00+00:00"):
            reconcile_commitment(commitment)
        with freeze_time("2025-01-03 12:00:00+00:00"):
            reconcile_commitment(commitment)
            rows = list(
                commitment.period_rows.order_by("period_start").values_list(
                    "balance_out", flat=True
                )
            )
            client = APIClient()
            client.force_authenticate(self.user)
            response = client.get("/api/v2/commitments/")

        self.assertEqual(rows, [600, 100])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["commitments"][0]["balance"], 100)

    @freeze_time("2026-01-01 12:00:00+00:00")
    def test_adjustment_wins_period_close_tie(self):
        commitment = self.commitment(start_date=date(2026, 1, 1), max_balance=100)
        reconcile_commitment(commitment)
        period_end = datetime(2026, 1, 1, 23, tzinfo=UTC)
        CommitmentAdjustment.objects.create(
            commitment=commitment,
            seq=2,
            kind=CommitmentAdjustment.KIND_MANUAL,
            amount=200,
            effective_at=period_end,
            reason="tie",
        )
        Commitment.objects.filter(pk=commitment.pk).update(needs_recompute=True)

        with freeze_time("2026-01-02 12:00:00+00:00"):
            recompute_commitment(commitment)

        row = commitment.period_rows.get()
        self.assertEqual((row.carryover_in, row.balance_out), (200, 100))

    @freeze_time("2026-01-01 08:00:00+00:00")
    def test_manual_adjustment_is_unclamped_until_close(self):
        commitment = self.commitment(start_date=date(2026, 1, 1), max_balance=600)
        reconcile_commitment(commitment)
        CommitmentAdjustment.objects.create(
            commitment=commitment,
            seq=2,
            kind=CommitmentAdjustment.KIND_MANUAL,
            amount=1000,
            effective_at=datetime(2026, 1, 1, 12, tzinfo=UTC),
            reason="mid-period",
        )
        Commitment.objects.filter(pk=commitment.pk).update(needs_recompute=True)

        with freeze_time("2026-01-02 12:00:00+00:00"):
            recompute_commitment(commitment)

        row = commitment.period_rows.get()
        self.assertEqual(row.carryover_in, 1000)
        self.assertEqual(row.balance_out, 600)

    @freeze_time("2026-03-28 12:00:00+00:00")
    def test_dst_periods_use_local_boundaries_and_absolute_accrual(self):
        commitment = self.commitment(
            start_date=date(2026, 3, 28), target=120, max_balance=5000
        )
        reconcile_commitment(commitment)
        self.session(
            datetime(2026, 3, 29, 0, tzinfo=UTC),
            datetime(2026, 3, 29, 2, tzinfo=UTC),
        )

        with freeze_time("2026-04-01 12:00:00+00:00"):
            rows = commitment.period_rows.order_by("period_start").values_list(
                "period_start",
                "period_end",
                "accrued_numerator",
                "session_count",
                "carryover_in",
                "balance_out",
            )
            recompute_commitment(commitment)
            first = list(rows.all())
            recompute_commitment(commitment)
            second = list(rows.all())

        spring = next(row for row in first if row[0].astimezone(PRAGUE).date() == date(2026, 3, 29))
        self.assertEqual(spring[1] - spring[0], timedelta(hours=23))
        self.assertEqual((spring[2], spring[3]), (1_200_000, 1))
        self.assertEqual(first, second)

    def test_replays_when_the_clocks_change_at_midnight(self):
        # Midnight is skipped on the first date and happens twice on the second.
        for start, zone in (
            (datetime(2026, 4, 23, 12, tzinfo=UTC), "Africa/Cairo"),
            (datetime(2026, 10, 31, 16, tzinfo=UTC), "America/Havana"),
        ):
            with self.subTest(zone=zone):
                Commitment.objects.all().delete()
                self.user.profile.timezone = zone
                self.user.profile.save(update_fields=["timezone"])
                with freeze_time(start), timezone.override(zone):
                    commitment = self.commitment()
                    reconcile_commitment(commitment)
                with freeze_time(start + timedelta(days=4)), timezone.override(zone):
                    recompute_commitment(commitment)
                    rows = list(commitment.period_rows.values_list("pk", "period_start"))
                    recompute_commitment(commitment)
                    self.assertEqual(list(commitment.period_rows.values_list("pk", "period_start")), rows)
                    self.assertEqual(len(rows), 4)

    @freeze_time("2026-04-01 12:00:00+00:00")
    def test_pre_anchor_mutation_is_accounting_noop(self):
        commitment = self.commitment(start_date=date(2026, 1, 1))
        anchor = timezone.now()
        definition = snapshot_commitment_definition(commitment)
        commitment.ledger_start_at = anchor
        commitment.save(update_fields=["ledger_start_at"])
        CommitmentRevision.objects.create(
            commitment=commitment,
            effective_from_instant=anchor,
            status=CommitmentRevision.STATUS_ACTIVE,
            **definition,
        )
        CommitmentAdjustment.objects.create(
            commitment=commitment,
            seq=1,
            kind=CommitmentAdjustment.KIND_OPENING,
            amount=77,
            effective_at=anchor,
            reason="cutover",
        )
        old_instant = anchor - timedelta(days=2)
        self.assertFalse(mutation_affects_ledger(commitment, old_instant))
        session = self.session(old_instant - timedelta(hours=1), old_instant)
        self.assertTrue(Commitment.objects.get(pk=commitment.pk).needs_recompute)

        SessionMutationService.mutate_session(
            session.pk,
            user=self.user,
            note="pre-anchor edit",
        )
        recompute_commitment(commitment)
        commitment.refresh_from_db()

        self.assertEqual(current_balance(commitment), 77)
        self.assertFalse(commitment.needs_recompute)
        self.assertFalse(commitment.period_rows.exists())

    @freeze_time("2026-07-03 12:00:00+00:00")
    def test_session_commitment_uses_count_not_time_numerator(self):
        commitment = self.commitment(
            commitment_type="sessions",
            start_date=date(2026, 7, 1),
            target=1,
        )
        self.session(
            datetime(2026, 7, 1, 8, tzinfo=UTC),
            datetime(2026, 7, 1, 18, tzinfo=UTC),
        )
        recompute_commitment(commitment)
        first_row = commitment.period_rows.order_by("period_start").first()

        self.assertEqual(first_row.session_count, 1)
        self.assertEqual(first_row.accrued_numerator, 6_000_000)
        self.assertEqual(first_row.balance_out, 0)

    @freeze_time("2026-07-03 12:00:00+00:00")
    def test_non_banking_periods_record_accrual_without_moving_balance(self):
        commitment = self.commitment(
            banking_enabled=False,
            start_date=date(2026, 7, 1),
            target=10,
        )
        commitment.ledger_start_at = datetime(2026, 7, 1, tzinfo=UTC)
        commitment.save(update_fields=["ledger_start_at"])
        CommitmentAdjustment.objects.create(
            commitment=commitment,
            seq=1,
            kind=CommitmentAdjustment.KIND_OPENING,
            amount=42,
            effective_at=commitment.ledger_start_at,
        )
        self.session(
            datetime(2026, 7, 1, 8, tzinfo=UTC),
            datetime(2026, 7, 1, 9, tzinfo=UTC),
        )
        recompute_commitment(commitment)
        rows = list(commitment.period_rows.order_by("period_start"))
        commitment.refresh_from_db()

        self.assertTrue(rows)
        self.assertEqual(rows[0].accrued_numerator, 600_000)
        self.assertTrue(all(row.balance_out == 42 for row in rows))
        self.assertEqual(current_balance(commitment), 42)

    @freeze_time("2026-07-03 12:00:00+00:00")
    def test_current_balance_matches_replay_and_ignores_future_adjustments(self):
        commitment = self.commitment(start_date=date(2026, 7, 1))
        self.assertEqual(current_balance(commitment), 0)
        recompute_commitment(commitment)
        CommitmentAdjustment.objects.create(
            commitment=commitment,
            seq=2,
            kind=CommitmentAdjustment.KIND_MANUAL,
            amount=17,
            effective_at=timezone.now(),
        )
        CommitmentAdjustment.objects.create(
            commitment=commitment,
            seq=3,
            kind=CommitmentAdjustment.KIND_MANUAL,
            amount=1000,
            effective_at=timezone.now() + timedelta(days=1),
        )
        fresh = Commitment.objects.get(pk=commitment.pk)
        expected = current_balance(fresh)
        self.assertEqual(expected, -183)
        recompute_commitment(commitment)
        self.assertEqual(current_balance(commitment), expected)
        self.assertEqual(current_balance(Commitment.objects.get(pk=commitment.pk)), expected)
