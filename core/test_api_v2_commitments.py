from datetime import datetime, timezone as datetime_timezone

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from freezegun import freeze_time
from rest_framework.test import APIClient

from core.api_v2.commitments import _filter_payload
from core.commitments import current_balance
from core.models import (
    Commitment,
    CommitmentAdjustment,
    CommitmentPeriod,
    CommitmentRevision,
    Context,
    Projects,
    SubProjects,
    Tag,
)
from core.services import SessionMutationService


UTC = datetime_timezone.utc


class V2CommitmentsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="v2-commitments", email="v2-commitments@example.com"
        )
        self.project = Projects.objects.create(user=self.user, name="Focus")
        self.other_project = Projects.objects.create(user=self.user, name="Exercise")
        self.foreign_user = User.objects.create_user(
            username="commitment-foreign", email="commitment-foreign@example.com"
        )
        self.foreign_project = Projects.objects.create(
            user=self.foreign_user, name="Foreign"
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_filter_ids_use_one_query_and_stay_in_the_right_lists(self):
        commitment = Commitment.objects.create(
            user=self.user, project=self.project, commitment_type="time", period="weekly", target=60
        )
        tag = Tag.objects.create(user=self.user, name="Reading")
        commitment.include_projects.add(self.other_project, self.project)
        commitment.exclude_tags.add(tag)
        with self.assertNumQueries(1):
            filters = _filter_payload(commitment)
        self.assertEqual(filters["include_project_ids"], [self.project.pk, self.other_project.pk])
        self.assertEqual(filters["exclude_tag_ids"], [tag.pk])
        self.assertEqual(filters["include_tag_ids"], [])
        self.assertEqual(len(filters), 8)

    def test_a_limit_whose_projects_were_all_deleted_never_becomes_no_limit(self):
        area = Context.objects.create(user=self.user, name="Area")
        doomed = Projects.objects.create(user=self.user, name="Doomed", context=area)
        unrelated = Projects.objects.create(user=self.user, name="Unrelated", context=area)
        commitment_id = self.client.post(
            reverse("api_v2:commitments"),
            {
                "aggregation_type": "context", "context_id": area.pk, "commitment_type": "time",
                "period": "weekly", "target_value": 60, "include_project_ids": [doomed.pk],
            },
            format="json",
        ).json()["id"]
        detail = reverse("api_v2:commitment-detail", args=[commitment_id])
        restart = reverse("api_v2:commitment-restart", args=[commitment_id])
        self.assertEqual(self.client.get(detail).json()["lost_filters"], [])
        self.client.delete(reverse("api_v2:project-detail", args=[doomed.pk]))

        self.assertEqual(self.client.get(detail).json()["lost_filters"], ["include_project_ids"])

        def listed(applies_to):
            url = reverse("api_v2:commitments")
            return self.client.get(url, {"applies_to": applies_to}).json()["count"]

        self.assertEqual(listed(f"project:{unrelated.pk}"), 0)
        self.assertEqual(listed(f"context:{area.pk}"), 1)  # Its own target still leads to it.
        suggestions = self.client.get("/api/v2/recommendations/timers/").json()
        self.assertEqual(suggestions["commitments"], [])

        refused = self.client.post(restart, {"keep_balance": True}, format="json")
        self.assertEqual(refused.status_code, 400)
        self.assertIn("include_project_ids", refused.json()["error"]["details"])
        self.assertEqual(self.client.get(detail).json()["generation"], 1)
        for chosen in ([unrelated.pk], []):
            restarted = self.client.post(
                restart, {"keep_balance": True, "changes": {"include_project_ids": chosen}}, format="json"
            ).json()
            self.assertEqual(restarted["lost_filters"], [])
            self.assertEqual(restarted["filters"]["include_project_ids"], chosen)

    def create_payload(self, **overrides):
        payload = {
            "aggregation_type": "project",
            "project_id": self.project.pk,
            "commitment_type": "time",
            "period": "daily",
            "start_date": "2026-01-01",
            "timezone": "Europe/Prague",
            "target_value": 60,
            "banking_enabled": True,
            "max_balance": 600,
            "min_balance": -600,
        }
        payload.update(overrides)
        return payload

    def create_commitment(self, **overrides):
        response = self.client.post(
            reverse("api_v2:commitments"),
            self.create_payload(**overrides),
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response

    def test_inactive_commitment_without_a_ledger_is_listed(self):
        Commitment.objects.create(
            user=self.user, project=self.project, period="weekly", target=60, active=False
        )
        response = self.client.get(reverse("api_v2:commitments"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["commitments"][0]["balance"], 0)

    def test_time_zone_folder_is_not_a_time_zone(self):
        url = reverse("api_v2:commitments")
        created = self.client.post(url, self.create_payload(timezone="Europe"), format="json")
        self.assertEqual(created.status_code, 400)
        commitment = self.create_commitment().data
        restarted = self.client.post(
            reverse("api_v2:commitment-restart", args=[commitment["id"]]),
            {"keep_balance": False, "changes": {"timezone": "Europe"}},
            format="json",
        )
        self.assertEqual(restarted.status_code, 400)

    @freeze_time("2026-01-01 12:00:00+00:00")
    def test_crud_list_duplicate_target_and_foreign_detail(self):
        created = self.create_commitment()
        payload = created.json()
        commitment_id = payload["id"]
        self.assertEqual(payload["version"], 1)
        self.assertEqual(
            payload["target"],
            {"kind": "project", "id": self.project.pk, "name": "Focus"},
        )
        self.assertEqual(payload["target_value"], 60.0)
        self.assertEqual(payload["filters"]["include_project_ids"], [])
        self.assertEqual(payload["current_surplus"], -60.0)
        self.assertIsNone(payload["pending_revision"])

        listed = self.client.get(reverse("api_v2:commitments"))
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["count"], 1)
        self.assertEqual(listed.json()["commitments"][0]["id"], commitment_id)

        detail = self.client.get(
            reverse("api_v2:commitment-detail", args=[commitment_id])
        )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["id"], commitment_id)

        duplicate = self.client.post(
            reverse("api_v2:commitments"), self.create_payload(), format="json"
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json()["error"]["code"], "conflict")
        self.assertEqual(
            duplicate.json()["error"]["message"],
            "This project already has a commitment.",
        )

        foreign = self.client.get(
            reverse(
                "api_v2:commitment-detail",
                args=[
                    Commitment.objects.create(
                        user=self.foreign_user,
                        project=self.foreign_project,
                        aggregation_type="project",
                        commitment_type="time",
                        period="daily",
                        start_date="2026-01-01",
                        target=10,
                    ).pk
                ],
            )
        )
        self.assertEqual(foreign.status_code, 404)
        self.assertEqual(foreign.json()["error"]["code"], "not_found")

        deleted = self.client.delete(
            reverse("api_v2:commitment-detail", args=[commitment_id]),
            HTTP_IF_MATCH="1",
        )
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(
            self.client.delete(
                reverse("api_v2:commitment-detail", args=[commitment_id]),
                HTTP_IF_MATCH="not-an-integer",
            ).status_code,
            204,
        )

    @freeze_time("2026-01-01 12:00:00+00:00")
    def test_applies_to_filters_with_shared_commitment_rules(self):
        context = Context.objects.create(user=self.user, name="Study")
        tag = Tag.objects.create(user=self.user, name="Deep")
        scoped = Projects.objects.create(
            user=self.user, name="Scoped", context=context
        )
        scoped.tags.add(tag)
        child = SubProjects.objects.create(
            user=self.user, parent_project=scoped, name="Child"
        )
        unrelated = Projects.objects.create(user=self.user, name="Unrelated")
        commitments = [
            Commitment.objects.create(
                user=self.user,
                aggregation_type="project",
                project=scoped,
                target=10,
            ),
            Commitment.objects.create(
                user=self.user,
                aggregation_type="subproject",
                subproject=child,
                target=10,
            ),
            Commitment.objects.create(
                user=self.user,
                aggregation_type="context",
                context=context,
                target=10,
            ),
            Commitment.objects.create(
                user=self.user,
                aggregation_type="tag",
                tag=tag,
                target=10,
            ),
            Commitment.objects.create(
                user=self.user,
                aggregation_type="project",
                project=unrelated,
                target=10,
            ),
        ]

        for kind, target in (
            ("project", scoped),
            ("subproject", child),
            ("context", context),
            ("tag", tag),
        ):
            with self.subTest(kind=kind):
                response = self.client.get(
                    reverse("api_v2:commitments"),
                    {"applies_to": f"{kind}:{target.pk}"},
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    {item["id"] for item in response.json()["commitments"]},
                    {commitment.pk for commitment in commitments[:4]},
                )

        malformed = self.client.get(
            reverse("api_v2:commitments"), {"applies_to": "project:not-an-id"}
        )
        self.assertEqual(malformed.status_code, 400)
        foreign = self.client.get(
            reverse("api_v2:commitments"),
            {"applies_to": f"project:{self.foreign_project.pk}"},
        )
        self.assertEqual(foreign.status_code, 404)

    @freeze_time("2026-01-01 12:00:00+00:00")
    def test_patch_pending_stale_version_and_restart_required(self):
        commitment = self.create_commitment().json()
        url = reverse("api_v2:commitment-detail", args=[commitment["id"]])
        response = self.client.patch(
            url,
            {"target_value": 90, "max_balance": 700},
            format="json",
            HTTP_IF_MATCH="1",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["version"], 2)
        self.assertEqual(response.json()["target_value"], 60.0)
        self.assertEqual(response.json()["max_balance"], 600.0)
        self.assertEqual(
            response.json()["pending_revision"]["changes"],
            {"target_value": 90.0, "max_balance": 700.0},
        )

        stale = self.client.patch(
            url,
            {"target_value": 30},
            format="json",
            HTTP_IF_MATCH="1",
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["error"]["code"], "version_conflict")
        self.assertEqual(stale.json()["error"]["details"]["current"]["version"], 2)

        restart_only = self.client.patch(
            url,
            {"period": "weekly"},
            format="json",
            HTTP_IF_MATCH="2",
        )
        self.assertEqual(restart_only.status_code, 400)
        self.assertEqual(restart_only.json()["error"]["code"], "restart_required")
        self.assertIn("period", restart_only.json()["error"]["message"])

    @freeze_time("2026-01-01 12:00:00+00:00")
    def test_restart_keep_reset_generation_balance_and_if_match(self):
        commitment = self.create_commitment().json()
        SessionMutationService.create_session(
            user=self.user,
            project=self.project,
            start_time=datetime(2026, 1, 1, 13, tzinfo=UTC),
            end_time=datetime(2026, 1, 1, 15, tzinfo=UTC),
        )
        url = reverse("api_v2:commitment-restart", args=[commitment["id"]])
        with freeze_time("2026-01-02 13:00:00+00:00"):
            kept = self.client.post(
                url,
                {"keep_balance": True},
                format="json",
                HTTP_IF_MATCH="1",
            )
        self.assertEqual(kept.status_code, 200, kept.content)
        self.assertEqual(kept.json()["generation"], 2)
        self.assertEqual(kept.json()["balance"], 60.0)
        self.assertEqual(kept.json()["version"], 2)

        stale = self.client.post(
            url,
            {"keep_balance": False},
            format="json",
            HTTP_IF_MATCH="1",
        )
        self.assertEqual(stale.status_code, 409)

        ambiguous_type_change = self.client.post(
            url,
            {"keep_balance": False, "changes": {"commitment_type": "sessions"}},
            format="json",
            HTTP_IF_MATCH="2",
        )
        self.assertEqual(ambiguous_type_change.status_code, 400)
        self.assertIn(
            "target is required",
            str(ambiguous_type_change.json()["error"]["details"]),
        )
        current = Commitment.objects.get(pk=commitment["id"])
        self.assertEqual(
            (current.commitment_type, current.target, current.generation, current.version),
            ("time", 60, 2, 2),
        )

        with freeze_time("2026-01-02 14:00:00+00:00"):
            reset = self.client.post(
                url,
                {"keep_balance": False, "changes": {"target_value": 30}},
                format="json",
                HTTP_IF_MATCH="2",
            )
        self.assertEqual(reset.status_code, 200, reset.content)
        self.assertEqual(reset.json()["generation"], 3)
        self.assertEqual(reset.json()["balance"], 0.0)
        self.assertEqual(reset.json()["target_value"], 30.0)

    @freeze_time("2026-01-01 12:00:00+00:00")
    def test_delete_removes_all_restarted_generation_history(self):
        commitment = self.create_commitment().json()
        detail_url = reverse(
            "api_v2:commitment-detail", args=[commitment["id"]]
        )
        with freeze_time("2026-01-03 12:00:00+00:00"):
            self.client.get(detail_url)
            periods = self.client.get(reverse('api_v2:commitment-periods', args=[commitment['id']])).json()['periods']
            self.assertTrue(periods)
            self.assertEqual(periods[0]['target'], 60)
            self.assertFalse(periods[0]['met'])
        with freeze_time("2026-01-03 13:00:00+00:00"):
            restarted = self.client.post(
                reverse("api_v2:commitment-restart", args=[commitment["id"]]),
                {
                    "keep_balance": False,
                    "changes": {
                        "commitment_type": "sessions",
                        "target_value": 2,
                    },
                },
                format="json",
                HTTP_IF_MATCH="1",
            )
        self.assertEqual(restarted.status_code, 200, restarted.content)
        with freeze_time("2026-01-04 14:00:00+00:00"):
            self.client.get(detail_url)

        self.assertGreaterEqual(
            CommitmentRevision.objects.filter(
                commitment_id=commitment["id"]
            ).count(),
            2,
        )
        self.assertGreaterEqual(
            CommitmentPeriod.objects.filter(
                commitment_id=commitment["id"]
            ).count(),
            2,
        )

        deleted = self.client.delete(
            detail_url,
            HTTP_IF_MATCH=str(restarted.json()["version"]),
        )

        self.assertEqual(deleted.status_code, 204, deleted.content)
        self.assertFalse(Commitment.objects.filter(pk=commitment["id"]).exists())
        self.assertFalse(
            CommitmentRevision.objects.filter(
                commitment_id=commitment["id"]
            ).exists()
        )
        self.assertFalse(
            CommitmentPeriod.objects.filter(
                commitment_id=commitment["id"]
            ).exists()
        )

    @freeze_time("2026-01-01 08:00:00+00:00")
    def test_manual_adjustment_is_unclamped_then_clamped_at_close(self):
        commitment = self.create_commitment(target_value=100).json()
        response = self.client.post(
            reverse("api_v2:commitment-adjustments", args=[commitment["id"]]),
            {"amount": 1000, "reason": "correction"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["amount"], 1000)
        self.assertEqual(response.json()["reason"], "correction")
        self.assertEqual(response.json()["balance"], 1000.0)
        self.assertEqual(
            Commitment.objects.get(pk=commitment["id"]).version, 2
        )

        with freeze_time("2026-01-02 12:00:00+00:00"):
            detail = self.client.get(
                reverse("api_v2:commitment-detail", args=[commitment["id"]])
            )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["balance"], 600.0)

    @freeze_time("2026-04-01 12:00:00+00:00")
    def test_session_patch_pre_anchor_warning_conditions(self):
        commitment = self.create_commitment(start_date="2026-04-01").json()
        before_anchor = SessionMutationService.create_session(
            user=self.user,
            project=self.project,
            start_time=datetime(2026, 3, 30, 8, tzinfo=UTC),
            end_time=datetime(2026, 3, 30, 9, tzinfo=UTC),
        )
        response = self.client.patch(
            reverse("api_v2:session-detail", args=[before_anchor.pk]),
            {"note": "old correction"},
            format="json",
            HTTP_IF_MATCH="1",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["commitment_history_unaffected"])

        deleted_before_anchor = SessionMutationService.create_session(
            user=self.user,
            project=self.project,
            start_time=datetime(2026, 3, 31, 8, tzinfo=UTC),
            end_time=datetime(2026, 3, 31, 9, tzinfo=UTC),
        )
        response = self.client.delete(
            reverse("api_v2:session-detail", args=[deleted_before_anchor.pk]),
            HTTP_IF_MATCH="1",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["commitment_history_unaffected"])

        after_anchor = SessionMutationService.create_session(
            user=self.user,
            project=self.project,
            start_time=datetime(2026, 4, 1, 13, tzinfo=UTC),
            end_time=datetime(2026, 4, 1, 14, tzinfo=UTC),
        )
        with freeze_time("2026-04-02 12:00:00+00:00"):
            response = self.client.patch(
                reverse("api_v2:session-detail", args=[after_anchor.pk]),
                {"note": "new correction"},
                format="json",
                HTTP_IF_MATCH="1",
            )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("commitment_history_unaffected", response.json())

        self.client.delete(
            reverse("api_v2:commitment-detail", args=[commitment["id"]])
        )
        no_commitment = SessionMutationService.create_session(
            user=self.user,
            project=self.project,
            start_time=datetime(2026, 3, 29, 8, tzinfo=UTC),
            end_time=datetime(2026, 3, 29, 9, tzinfo=UTC),
        )
        response = self.client.patch(
            reverse("api_v2:session-detail", args=[no_commitment.pk]),
            {"note": "without commitment"},
            format="json",
            HTTP_IF_MATCH="1",
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("commitment_history_unaffected", response.json())


class V2CommitmentRestartScopeTests(TestCase):
    """Restarting can move a commitment to a new scope (the edit form's restart)."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="v2-restart-scope", email="v2-restart-scope@example.com"
        )
        self.project = Projects.objects.create(user=self.user, name="Focus")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_restart_with_a_new_scope_keeps_the_balance(self):
        new_context = Context.objects.create(user=self.user, name="Exercise")
        commitment = Commitment.objects.create(
            user=self.user,
            project=self.project,
            aggregation_type="project",
            commitment_type="time",
            period="weekly",
            target=300,
            ledger_start_at=datetime(2026, 1, 1, tzinfo=UTC),
            start_date="2026-01-01",
            active=False,
        )
        CommitmentAdjustment.objects.create(
            commitment=commitment,
            seq=1,
            kind=CommitmentAdjustment.KIND_OPENING,
            amount=-60,
            effective_at=commitment.ledger_start_at,
        )

        response = self.client.post(
            reverse("api_v2:commitment-restart", args=[commitment.pk]),
            {
                "keep_balance": True,
                "changes": {"aggregation_type": "context", "context_id": new_context.pk},
            },
            format="json",
            HTTP_IF_MATCH=str(commitment.version),
        )

        self.assertEqual(response.status_code, 200, response.content)
        commitment.refresh_from_db()
        self.assertEqual(commitment.generation, 2)
        self.assertEqual(commitment.aggregation_type, "context")
        self.assertEqual(commitment.context, new_context)
        self.assertIsNone(commitment.project)
        self.assertEqual(current_balance(commitment), -60)
        self.assertEqual(
            response.json()["target"],
            {"kind": "context", "id": new_context.pk, "name": "Exercise"},
        )

    def test_a_scope_that_belongs_to_someone_else_is_not_found(self):
        other = User.objects.create_user(username="v2-other-scope", email="o@example.com")
        foreign = Context.objects.create(user=other, name="Theirs")
        commitment = Commitment.objects.create(
            user=self.user,
            project=self.project,
            aggregation_type="project",
            commitment_type="time",
            period="weekly",
            target=300,
            start_date="2026-01-01",
        )
        response = self.client.post(
            reverse("api_v2:commitment-restart", args=[commitment.pk]),
            {"keep_balance": True, "changes": {"aggregation_type": "context", "context_id": foreign.pk}},
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        commitment.refresh_from_db()
        self.assertEqual(commitment.generation, 1)
