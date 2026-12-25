import io
import os
import re
import shutil
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from freezegun import freeze_time

from core.commitments import (
    calculate_commitment_streak,
    get_commitment_progress,
    get_commitment_sessions_queryset,
)
from core.models import Commitment, Projects, Sessions, SubProjects
from core.temp_uploads import discard_upload, sweep
from core.templatetags.markdown_render import markdown
from core.utils import calculate_daily_activity_streak, get_period_bounds


class MarkdownRenderTests(TestCase):
    def test_pipe_table_renders_as_table(self):
        rendered = markdown(
            "| Lift | Recent log | Verdict |\n"
            "| --- | --- | --- |\n"
            "| Bench press | 55kg x 6 | Decent novice |"
        )

        self.assertIn("<table>", rendered)
        self.assertIn("<th>Lift</th>", rendered)
        self.assertIn("<td>Bench press</td>", rendered)
        self.assertNotIn("<p>| Lift |", rendered)

    def test_single_tilde_renders_as_strikethrough(self):
        rendered = markdown("testing ~single tilde~ support")

        self.assertIn("<del>single tilde</del>", rendered)
        self.assertNotIn("<sub>single tilde</sub>", rendered)

    def test_inline_subscript_style_tilde_is_left_literal(self):
        rendered = markdown("H~2~O")

        self.assertIn("H~2~O", rendered)
        self.assertNotIn("<sub>2</sub>", rendered)
        self.assertNotIn("<del>2</del>", rendered)


class HealthzTests(TestCase):
    def test_healthz_requires_no_authentication(self):
        response = self.client.get("/healthz/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})


class PwaTests(TestCase):
    def test_service_worker_precaches_only_files_that_exist(self):
        """cache.addAll is all-or-nothing: one 404 rejects the install and the
        service worker never activates, taking offline support with it."""
        root = Path(settings.BASE_DIR)
        source = (
            root / "core" / "static" / "core" / "pwa" / "service-worker.js"
        ).read_text(encoding="utf-8")
        block = source.split("PRECACHE_URLS = [", 1)[1].split("]", 1)[0]
        urls = re.findall(r'"(/static/[^"]+)"', block)

        self.assertTrue(urls, "precache list is empty — did the format change?")
        for ref in urls:
            with self.subTest(static=ref):
                relative = ref[len("/static/"):]
                app_dir = relative.split("/", 1)[0]
                self.assertTrue(
                    (root / app_dir / "static" / relative).is_file(),
                    f"{ref} is precached but does not exist on disk",
                )


class PendingImportCleanupTests(TestCase):
    """Uploads are staged on disk between the import POST and the stream GET,
    so one that is never streamed has to be swept."""

    def setUp(self):
        media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media_root, ignore_errors=True)
        media = override_settings(MEDIA_ROOT=media_root)
        media.enable()
        self.addCleanup(media.disable)

        self.media_root = media_root
        self.temp_dir = os.path.join(media_root, "temp")

    def _write_staged(self, name: str, age_hours: float) -> str:
        os.makedirs(self.temp_dir, exist_ok=True)
        path = os.path.join(self.temp_dir, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        stamp = time.time() - age_hours * 3600
        os.utime(path, (stamp, stamp))
        return path

    def test_sweep_removes_only_uploads_past_the_age_threshold(self):
        stale = self._write_staged("import_stale.json", age_hours=48)
        fresh = self._write_staged("import_fresh.json", age_hours=1)

        removed, freed = sweep(max_age_seconds=24 * 3600, dry_run=True)
        self.assertEqual(removed, [stale])
        self.assertEqual(freed, 2)
        self.assertTrue(os.path.exists(stale), "dry run must not delete")

        removed, freed = sweep(max_age_seconds=24 * 3600)
        self.assertEqual(removed, [stale])
        self.assertEqual(freed, 2)
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(fresh))

    def test_sweep_is_a_no_op_when_nothing_has_been_staged_yet(self):
        self.assertEqual(sweep(max_age_seconds=0), ([], 0))

    def test_discard_upload_refuses_paths_outside_the_staging_directory(self):
        outside = os.path.join(self.media_root, "keep_me.json")
        with open(outside, "w", encoding="utf-8") as f:
            f.write("{}")

        self.assertFalse(discard_upload(outside))
        self.assertTrue(os.path.exists(outside))
        self.assertFalse(discard_upload(os.path.join(self.temp_dir, "gone.json")))

    def test_clear_temp_uploads_command_sweeps_stale_uploads(self):
        stale = self._write_staged("import_stale.json", age_hours=48)
        fresh = self._write_staged("import_fresh.json", age_hours=1)

        out = io.StringIO()
        call_command("clear_temp_uploads", "--older-than-hours=24", stdout=out)
        output = out.getvalue()

        self.assertIn("Removed", output)
        self.assertIn("import_stale.json", output)
        self.assertNotIn("import_fresh.json", output)
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(fresh))


class PeriodBoundsTests(TestCase):
    def test_bounds_of_every_period(self):
        cases = (
            ('daily', datetime(2025, 6, 15, 14, 30), datetime(2025, 6, 15), datetime(2025, 6, 16)),
            # Weeks start on Monday.
            ('weekly', datetime(2025, 6, 18, 14, 30), datetime(2025, 6, 16), datetime(2025, 6, 23)),
            ('fortnightly', datetime(2025, 6, 18, 14, 30), datetime(2025, 6, 16), datetime(2025, 6, 30)),
            ('monthly', datetime(2025, 6, 15, 14, 30), datetime(2025, 6, 1), datetime(2025, 7, 1)),
            ('quarterly', datetime(2025, 11, 15, 14, 30), datetime(2025, 10, 1), datetime(2026, 1, 1)),
            ('yearly', datetime(2025, 6, 15, 14, 30), datetime(2025, 1, 1), datetime(2026, 1, 1)),
        )
        for period, reference, start, end in cases:
            with self.subTest(period=period):
                self.assertEqual(
                    get_period_bounds(period, timezone.make_aware(reference)),
                    (timezone.make_aware(start), timezone.make_aware(end)),
                )

    def test_fortnights_follow_on_through_a_53_week_year(self):
        starts = [datetime(2026, 12, 14), datetime(2026, 12, 28), datetime(2027, 1, 11), datetime(2027, 1, 25)]
        for start, end in zip(starts, starts[1:]):
            for day in range(14):
                self.assertEqual(
                    get_period_bounds("fortnightly", timezone.make_aware(start + timedelta(days=day))),
                    (timezone.make_aware(start), timezone.make_aware(end)),
                )


@freeze_time("2026-09-09 12:00:00+00:00")
class CommitmentProgressTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='progressuser')
        self.project = Projects.objects.create(user=self.user, name='Progress Test Project')

    def _progress(self, commitment_type, target, *session_minutes):
        period_start, _ = get_period_bounds('weekly')
        commitment = Commitment.objects.create(
            user=self.user,
            project=self.project,
            commitment_type=commitment_type,
            period='weekly',
            target=target,
            start_date=period_start.date(),
        )
        for hour, minutes in enumerate(session_minutes, start=1):
            session_start = period_start + timedelta(hours=hour)
            Sessions.objects.create(
                user=self.user,
                project=self.project,
                start_time=session_start,
                end_time=session_start + timedelta(minutes=minutes),
            )
        return get_commitment_progress(commitment)

    def test_progress_with_no_sessions(self):
        progress = self._progress('time', 300)

        self.assertEqual(progress['actual'], 0)
        self.assertEqual(progress['target'], 300)
        self.assertEqual(progress['percentage'], 0)
        self.assertEqual(progress['status'], 'behind')

    def test_time_based_progress(self):
        progress = self._progress('time', 100, 60)

        self.assertEqual(progress['actual'], 60)
        self.assertEqual(progress['percentage'], 60.0)
        self.assertEqual(progress['status'], 'on-track')

    def test_session_based_progress(self):
        progress = self._progress('sessions', 5, 30, 30, 30)

        self.assertEqual(progress['actual'], 3)
        self.assertEqual(progress['target'], 5)
        self.assertEqual(progress['percentage'], 60.0)

    def test_more_than_the_target_is_complete_at_100_percent(self):
        progress = self._progress('sessions', 2, 30, 30, 30)

        self.assertEqual(progress['status'], 'complete')
        self.assertEqual(progress['percentage'], 100)


class DailyStreakTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='streakuser')
        self.project = Projects.objects.create(user=self.user, name='Streak Test Project')

    def _streak(self, *days_ago):
        """The streak after an hour logged on each of these days."""
        now = timezone.localtime()
        for days in days_ago:
            end = now - timedelta(days=days)
            Sessions.objects.create(
                user=self.user,
                project=self.project,
                start_time=end - timedelta(hours=1),
                end_time=end,
            )
        return calculate_daily_activity_streak(self.user)['current_streak']

    def test_streak_zero_with_no_sessions(self):
        self.assertEqual(self._streak(), 0)

    def test_streak_counts_consecutive_days(self):
        self.assertEqual(self._streak(0, 1, 2), 3)

    def test_streak_breaks_on_gap_day(self):
        self.assertEqual(self._streak(0, 2), 1)

    def test_streak_starts_from_yesterday_if_no_activity_today(self):
        self.assertEqual(self._streak(1, 2), 2)


class CommitmentStreakTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='commitstreakuser')
        self.project = Projects.objects.create(
            user=self.user, name='Commitment Streak Test Project'
        )

    def _daily_commitment(self, *, started_days_ago, **fields):
        return Commitment.objects.create(
            user=self.user,
            project=self.project,
            period='daily',
            start_date=timezone.localdate() - timedelta(days=started_days_ago),
            **fields,
        )

    def _log(self, *, days_ago, minutes):
        day_start, _ = get_period_bounds(
            'daily', timezone.localtime() - timedelta(days=days_ago)
        )
        start = day_start + timedelta(hours=6)
        Sessions.objects.create(
            user=self.user,
            project=self.project,
            start_time=start,
            end_time=start + timedelta(minutes=minutes),
        )

    def test_a_new_commitment_has_no_streak_and_one_current_period(self):
        commitment = Commitment.objects.create(
            user=self.user,
            project=self.project,
            commitment_type='time',
            period='weekly',
            target=300,
        )
        result = calculate_commitment_streak(commitment)
        self.assertEqual(result['current_streak'], 0)
        self.assertEqual([p['is_current'] for p in result['periods']], [True])

    def test_commitment_streak_counts_consecutive_met_periods(self):
        commitment = self._daily_commitment(
            started_days_ago=2, commitment_type='sessions', target=1
        )
        self._log(days_ago=2, minutes=60)
        self._log(days_ago=1, minutes=60)

        self.assertEqual(calculate_commitment_streak(commitment)['current_streak'], 2)

    def test_streak_preserved_by_bank(self):
        commitment = self._daily_commitment(
            started_days_ago=3,
            commitment_type='time',
            target=60,
            banking_enabled=True,
            max_balance=600,
            min_balance=-600,
        )
        self._log(days_ago=3, minutes=120)  # banks 60
        self._log(days_ago=2, minutes=30)  # 30 short, covered by the bank
        self._log(days_ago=1, minutes=60)

        result = calculate_commitment_streak(commitment)
        self.assertEqual(result['current_streak'], 3)
        self.assertEqual(
            [(p['met'], p['saved_by_bank']) for p in result['periods'] if not p['is_current']],
            [(True, False), (True, True), (True, False)],
        )

    def test_streak_breaks_when_bank_insufficient(self):
        commitment = self._daily_commitment(
            started_days_ago=3,
            commitment_type='time',
            target=60,
            banking_enabled=True,
            max_balance=600,
            min_balance=-600,
        )
        self._log(days_ago=3, minutes=70)  # banks 10
        # Nothing two days ago: 60 short, more than the bank holds.
        self._log(days_ago=1, minutes=60)

        self.assertEqual(calculate_commitment_streak(commitment)['current_streak'], 1)


class CommitmentComposableRulesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='commitrulesuser')
        alpha = Projects.objects.create(user=self.user, name='Alpha')
        beta = Projects.objects.create(user=self.user, name='Beta')
        self.sp1 = SubProjects.objects.create(user=self.user, name='SP1', parent_project=alpha)
        self.sp2 = SubProjects.objects.create(user=self.user, name='SP2', parent_project=alpha)
        self.bounds = get_period_bounds('daily')
        self.sp1_session = self._session(alpha, hour=10)
        self.sp1_session.subprojects.add(self.sp1)
        self.sp2_session = self._session(alpha, hour=12)
        self.sp2_session.subprojects.add(self.sp2)
        self._session(beta, hour=13)
        self.commitment = Commitment.objects.create(
            user=self.user,
            project=alpha,
            commitment_type='sessions',
            period='daily',
            target=1,
        )

    def _session(self, project, *, hour):
        start = self.bounds[0] + timedelta(hours=hour)
        return Sessions.objects.create(
            user=self.user, project=project, start_time=start, end_time=start + timedelta(hours=1)
        )

    def _counted_sessions(self):
        return list(get_commitment_sessions_queryset(self.commitment, *self.bounds))

    def test_project_scope_can_exclude_specific_subproject(self):
        self.commitment.exclude_subprojects.add(self.sp2)
        self.assertEqual(self._counted_sessions(), [self.sp1_session])

    def test_project_scope_can_include_only_selected_subproject(self):
        self.commitment.include_subprojects.add(self.sp2)
        self.assertEqual(self._counted_sessions(), [self.sp2_session])


class DstTransitionSessionTests(TestCase):
    def test_duration_is_real_elapsed_time_across_dst_changes(self):
        user = User.objects.create_user(username="dstuser")
        project = Projects.objects.create(user=user, name="DST Project")
        # 01:30 to 03:30 on the wall clock in Europe/Prague.
        for change, day, minutes in (
            ("spring forward", datetime(2026, 3, 29), 60.0),
            ("fall back", datetime(2026, 10, 25), 180.0),
        ):
            with self.subTest(change=change):
                session = Sessions.objects.create(
                    user=user,
                    project=project,
                    start_time=timezone.make_aware(day.replace(hour=1, minute=30)),
                    end_time=timezone.make_aware(day.replace(hour=3, minute=30)),
                )
                self.assertEqual(session.duration, minutes)
