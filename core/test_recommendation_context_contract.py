"""Independent integration checks for domain data crossing the Recommendation boundary."""

import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from freezegun import freeze_time

from core.models import Context, Projects, Sessions, SubProjects
from core.services.recommendation_state import RecommendationContextError, build_recommendation_state
from core.services.timer_recommendation_context import build_recommendation_candidates, build_recommendation_context
from core.services.timer_suggestions import evaluated_commitments


@freeze_time("2026-09-19 12:00:00+00:00")
class RecommendationContextContractTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("luna-contract", email="contract@example.com")
        self.project = Projects.objects.create(user=self.user, name="Own project")

    def payload(self):
        commitments = evaluated_commitments(self.user)
        candidates = build_recommendation_candidates(self.user, None, commitments)
        context = build_recommendation_context(self.user, None, candidates, commitments)
        return build_recommendation_state(candidates, context)

    def test_selected_context_limits_candidates_but_history_remains_account_wide(self):
        work = Context.objects.create(user=self.user, name="Work")
        chosen = Projects.objects.create(user=self.user, name="Work project", context=work)
        end = timezone.now() - timedelta(days=1)
        Sessions.objects.create(
            user=self.user, project=self.project, start_time=end - timedelta(minutes=10),
            end_time=end, note="Other-context history should remain evidence.",
        )
        candidates = build_recommendation_candidates(self.user, work, [])
        context = build_recommendation_context(self.user, work, candidates, [])
        candidate_ids = {candidate["project_id"] for candidate in candidates}
        self.assertIn(chosen.id, candidate_ids)
        self.assertNotIn(self.project.id, candidate_ids)
        self.assertIn(
            "Other-context history should remain evidence.",
            {row["note"] for row in context["recent_completed_sessions"]},
        )

    def test_other_account_and_malformed_foreign_links_never_supply_text(self):
        other = User.objects.create_user("luna-other", email="other@example.com")
        foreign = Projects.objects.create(
            user=other, name="FOREIGN_PROJECT", description="FOREIGN_DESCRIPTION",
        )
        sub = SubProjects.objects.create(
            user=other, parent_project=foreign, name="FOREIGN_SUBPROJECT",
            description="FOREIGN_SUBPROJECT_DESCRIPTION",
        )
        end = timezone.now() - timedelta(hours=1)
        Sessions.objects.create(
            user=other, project=foreign, start_time=end - timedelta(minutes=30),
            end_time=end, note="FOREIGN_NOTE",
        )
        # Legacy/imported malformed links must not defeat account isolation.
        Sessions.objects.create(
            user=self.user, project=foreign, start_time=end - timedelta(minutes=30),
            end_time=end, note="MALFORMED_FOREIGN_PROJECT_NOTE",
        )
        running = Sessions.objects.create(
            user=self.user, project=self.project, start_time=end,
        )
        running.subprojects.add(sub)
        Projects.objects.create(user=self.user, name="Available")

        serialized = json.dumps(self.payload())

        self.assertNotIn("FOREIGN", serialized)

    def test_a_session_with_too_many_subprojects_only_loses_its_own_candidate(self):
        end = timezone.now() - timedelta(days=1)
        session = Sessions.objects.create(
            user=self.user, project=self.project, start_time=end - timedelta(minutes=10), end_time=end,
        )
        session.subprojects.set([
            SubProjects.objects.create(user=self.user, parent_project=self.project, name=f"Part {n}")
            for n in range(60)
        ])
        payload = self.payload()
        self.assertEqual(
            [candidate["id"] for candidate in payload["candidates"]],
            [f"project:{self.project.id}:subprojects:", "no_activity"],
        )
        self.assertEqual(len(payload["recent_completed_sessions"][0]["subproject_ids"]), 60)

    def test_oversized_core_metadata_fails_closed(self):
        self.project.description = "x" * 70_000
        self.project.save()
        with self.assertRaisesRegex(RecommendationContextError, "too large"):
            self.payload()
