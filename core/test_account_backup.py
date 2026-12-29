import base64
import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, TransactionTestCase
from PIL import Image
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from core.models import (
    Commitment, CommitmentAdjustment, CommitmentPeriod, CommitmentRevision,
    Context, NotificationPreference, ProjectReading, Projects, ScheduledReminder, SessionSubproject, Sessions, SubProjects, Tag,
)
from core.services.account_backup import validate_backup
from core.services.backup_archive import read_archive
from core.services.backup_migrations import VERSION
from core.services.backup_records import BackupError, SECTIONS
from llm_insights.attachments import create_attachment
from llm_insights.models import LLMChat, LLMMessage
from llm_insights.openai_handler import OpenAIHandler
from llm_insights.session_context import SESSION_DATA_SLOT


def frozen_manifest(version):
    # Synthetic export from test_round_trip_and_replay. Keep past versions
    # independent of today's exporter, models and migration defaults.
    path = Path(__file__).parent / "testdata" / f"account-backup-v{version}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def fixture_zip(manifest):
    records = manifest["records"]
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for row in records.get("session_media", []):
            archive.writestr(row["file"]["path"], base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEklEQVR4nGNkaGCAAyYEEx8HABoEAIgBCl8RAAAAAElFTkSuQmCC"
            ))
        archive.writestr(records["profile"][0]["image"]["path"], base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEklEQVR4nGNkaGCAAyYEEx8HABoEAIgBCl8RAAAAAElFTkSuQmCC"
        ))
        archive.writestr(records["insight_attachments"][0]["file"]["path"], b"An attached draft.")
    return buffer.getvalue()


def v1_manifest(*, plans=True, email=False):
    manifest = frozen_manifest(2)
    manifest["version"] = 1
    records = manifest["records"]
    if not email:
        for field in ("weekly_review_email", "weekly_recap_model", "weekly_recap_effort"):
            del records["notification_preferences"][0][field]
    if not plans:
        del records["project_readings"]
        for project in records["projects"]:
            for field in ("due_date", "estimate_minutes", "metric_name", "metric_unit",
                          "metric_kind", "metric_start", "metric_target"):
                del project[field]
        for subproject in records["subprojects"]:
            del subproject["completed_at"]
    return manifest


class BackupMigrationTests(SimpleTestCase):
    def validate(self, manifest):
        with read_archive(io.BytesIO(fixture_zip(manifest))) as reader:
            return validate_backup(reader)

    def test_frozen_manifests_still_validate_and_cover_every_section(self):
        for version in range(2, VERSION + 1):
            with self.subTest(version=version):
                manifest = frozen_manifest(version)
                self.assertEqual(manifest["version"], version)
                self.assertTrue(all(manifest["records"].values()))
                self.assertEqual(self.validate(manifest)["version"], VERSION)
        self.assertEqual(frozen_manifest(VERSION)["records"].keys(), SECTIONS.keys())

    def test_v1_before_plans(self):
        records = self.validate(v1_manifest(plans=False))["records"]
        self.assertEqual(records["project_readings"], [])
        self.assertIsNone(records["subprojects"][0]["completed_at"])
        for project in records["projects"]:
            self.assertEqual(project["metric_kind"], "latest")
            self.assertEqual((project["metric_name"], project["metric_unit"]), ("", ""))
            for field in ("due_date", "estimate_minutes", "metric_start", "metric_target"):
                self.assertIsNone(project[field])

    def test_only_supported_integer_versions(self):
        for version in (0, -1, True, 1.0, "1", None, VERSION + 1):
            manifest = v1_manifest()
            manifest["version"] = version
            with self.subTest(version=version), self.assertRaises(BackupError):
                self.validate(manifest)

    def test_corruption_is_not_migrated_away(self):
        cases = {
            "partial email settings": lambda r: r["notification_preferences"][0].update(weekly_review_email=True),
            "missing preference": lambda r: r["notification_preferences"][0].pop("weekly_review_enabled"),
            "unknown field": lambda r: r["notification_preferences"][0].update(unknown=True),
            "malformed singleton": lambda r: r.update(notification_preferences=[None]),
            "plans without readings": lambda r: r.pop("project_readings"),
            "partial plan": lambda r: r["projects"][0].pop("metric_kind"),
            "incomplete subproject": lambda r: r["subprojects"][0].pop("completed_at"),
            "dangling link": lambda r: r["sessions"][0].update(project=r["sessions"][0]["id"]),
            "asset checksum": lambda r: r["profile"][0]["image"].update(sha256="0" * 64),
            "unknown section": lambda r: r.update(future_section=[]),
        }
        for case, change in cases.items():
            manifest = v1_manifest()
            change(manifest["records"])
            with self.subTest(case=case), self.assertRaises(BackupError):
                self.validate(manifest)
        for field, value in (("weekly_review_email", 1), ("weekly_recap_effort", "invalid"),
                             ("weekly_recap_model", None)):
            manifest = v1_manifest(email=True)
            manifest["records"]["notification_preferences"][0][field] = value
            with self.subTest(field=field), self.assertRaises(BackupError):
                self.validate(manifest)

    def test_v2_requires_even_fields_that_were_missing_in_v1(self):
        for plans in (True, False):
            manifest = v1_manifest(plans=plans, email=not plans)
            manifest["version"] = 2
            with self.subTest(plans=plans), self.assertRaises(BackupError):
                self.validate(manifest)


class AccountBackupTests(TransactionTestCase):
    def setUp(self):
        self.api = APIClient()
        self.source = User.objects.create_user("source", email="source@example.test")
        self.destination = User.objects.create_user("destination", email="destination@example.test")
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.enterContext(self.settings(MEDIA_ROOT=media.name))

    def download(self, *, files=False):
        self.api.force_authenticate(self.source)
        options = "?include_insights=true&include_attachments=true" if files else ""
        response = self.api.get(f"/api/v2/backup/{options}", HTTP_ACCEPT="application/zip")
        self.assertEqual(response.status_code, 200, getattr(response, "data", None))
        self.assertEqual(response["Content-Type"], "application/zip")
        self.assertIn("no-store", response["Cache-Control"])
        # Django's test client closes a streaming response when consumed.
        return b"".join(response.streaming_content)

    def submit(self, stage, data, token=None, *, user=None):
        self.api.force_authenticate(user or self.destination)
        body = {"file": SimpleUploadedFile("backup.zip", data, content_type="application/zip")}
        if token is not None:
            body["preview_token"] = token
        return self.api.post(f"/api/v2/backup/{stage}/", body, format="multipart")

    def preview(self, data):
        response = self.submit("preview", data)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_v1_preview_apply_replay_and_conflicting_preferences(self):
        data = fixture_zip(v1_manifest())
        preview = self.preview(data)
        self.assertTrue(preview["can_restore"])
        self.assertFalse(Projects.objects.filter(user=self.destination).exists())
        token = preview["preview_token"]
        # Equivalent after migration, but the token is bound to the exact ZIP.
        other = self.submit("restore", fixture_zip(frozen_manifest(2)), token)
        self.assertEqual(other.status_code, 409, other.data)
        response = self.submit("restore", data, token)
        self.assertEqual(response.status_code, 200, response.data)
        preference = NotificationPreference.objects.get(user=self.destination)
        self.assertTrue(preference.weekly_review_enabled)
        self.assertFalse(preference.weekly_review_email)
        self.assertEqual(preference.weekly_recap_model, "gpt-6-luna")
        self.assertEqual(preference.weekly_recap_effort, "medium")
        session = Sessions.objects.get(user=self.destination)
        self.assertEqual(session.project.metric_name, "Pages")
        self.assertEqual(session.project.readings.get().session, session)
        self.assertEqual(self.submit("restore", data, token).data["restored"], 0)

        preference.weekly_review_email = True
        preference.save()
        self.assertEqual(self.preview(data)["counts"]["notification_preferences"]["conflict"], 1)
        self.assertEqual(self.submit("restore", data, token).status_code, 409)
        preference.refresh_from_db()
        self.assertTrue(preference.weekly_review_email)

    def test_v1_explicit_email_preferences_survive(self):
        manifest = v1_manifest(email=True)
        manifest["records"]["notification_preferences"][0].update(
            weekly_review_email=True, weekly_recap_model="gpt-6-astra", weekly_recap_effort="high",
        )
        data = fixture_zip(manifest)
        response = self.submit("restore", data, self.preview(data)["preview_token"])
        self.assertEqual(response.status_code, 200, response.data)
        preference = NotificationPreference.objects.get(user=self.destination)
        self.assertTrue(preference.weekly_review_email)
        self.assertEqual(preference.weekly_recap_model, "gpt-6-astra")
        self.assertEqual(preference.weekly_recap_effort, "high")

    def test_original_v1_export_web_and_command(self):
        # Unmodified manifest from git 032f150, exported on a blank SQLite DB
        # with one fictional user, project and session. No external assets.
        manifest = frozen_manifest(1)
        self.assertEqual(manifest["version"], 1)
        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
        data = buffer.getvalue()
        report = self.preview(data)
        self.assertTrue(report["can_restore"])
        self.assertEqual(self.submit("restore", data, report["preview_token"]).status_code, 200)
        for user in [self.destination, self.recover(data)]:
            session = Sessions.objects.get(user=user)
            self.assertEqual(session.note, "Written by Autumn 032f150")
            self.assertEqual(session.project.name, "Old journal")
            self.assertFalse(session.media.exists())

    def test_frozen_v2_web_and_command(self):
        data = fixture_zip(frozen_manifest(2))
        preview = self.preview(data)
        self.assertEqual(preview["counts"]["session_media"]["add"], 0)
        self.assertEqual(self.submit("restore", data, preview["preview_token"]).status_code, 200)
        recovered = self.recover(data)
        self.assertEqual(Sessions.objects.get(user=recovered).note, Sessions.objects.get(user=self.destination).note)

    def test_backup_omits_existing_insights_by_default(self):
        LLMChat.objects.create(user=self.source, title="Private discussion", model="example")
        with ZipFile(io.BytesIO(self.download())) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        self.assertFalse(manifest["includes_insights"])
        self.assertFalse(manifest["includes_attachments"])
        self.assertEqual(manifest["records"]["insight_chats"], [])

    def test_insights_backup_compacts_legacy_payload_and_remaps_historical_filters(self):
        at = datetime(2026, 10, 5, 8, tzinfo=UTC)
        context = Context.objects.create(user=self.source, name="Studio")
        project = Projects.objects.create(user=self.source, name="Project", context=context)
        session = Sessions.objects.create(
            user=self.source, project=project, start_time=at,
            end_time=at + timedelta(hours=1), note="Passage that belongs in the session record.",
        )
        filters = {"context": str(context.pk), "include_projects": [str(project.pk)]}
        chat = LLMChat.objects.create(user=self.source, model="example", filters=filters)
        handler = OpenAIHandler(api_key="test-key")
        handler.initialize_chat(self.source.username, [session])
        instructions = handler._build_system_text()
        legacy_content = instructions.replace(SESSION_DATA_SLOT, handler.session_data)
        LLMMessage.objects.create(
            chat=chat, role="system", content=legacy_content,
            metadata={"session_filters": filters},
        )
        LLMMessage.objects.create(chat=chat, role="user", content="Question")
        LLMMessage.objects.create(chat=chat, role="assistant", content="**Reply**")

        with ZipFile(io.BytesIO(self.download(files=True))) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        records = manifest["records"]
        system = next(row for row in records["insight_messages"] if row["role"] == "system")
        self.assertEqual(system["content"], instructions)
        self.assertEqual(system["metadata"]["session_filters"], records["insight_chats"][0]["filters"])
        self.assertEqual(records["sessions"][0]["note"], session.note)

        # An existing archive created before compaction should restore too.
        system["content"] = legacy_content
        old_archive = io.BytesIO()
        with ZipFile(old_archive, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
        data = old_archive.getvalue()
        preview = self.preview(data)
        restored = self.submit("restore", data, preview["preview_token"])
        self.assertEqual(restored.status_code, 200, restored.data)
        new_chat = LLMChat.objects.get(user=self.destination)
        self.assertNotEqual(new_chat.pk, chat.pk)
        new_session = Sessions.objects.get(user=self.destination)
        self.assertEqual(new_session.note, session.note)
        new_system = new_chat.messages.get(role="system")
        self.assertEqual(new_system.content, instructions)
        self.assertEqual(new_system.metadata["session_filters"], {
            "context": str(new_session.project.context_id),
            "include_projects": [str(new_session.project_id)],
        })
        self.assertEqual(
            list(new_chat.messages.exclude(role="system").values_list("content", flat=True)),
            ["Question", "**Reply**"],
        )
        self.assertTrue(self.preview(data)["can_restore"])

    def test_round_trip_and_replay(self):
        at = datetime(2026, 10, 5, 8, tzinfo=UTC)
        context = Context.objects.create(user=self.source, name="Studio", description="Deep work")
        tag = Tag.objects.create(user=self.source, name="Build", color="#336699")
        Tag.objects.create(user=self.source, name="Unused", color="#558833")
        project = Projects.objects.create(user=self.source, name="A project", context=context, due_date=at.date(), metric_name='Pages')
        project.tags.add(tag)
        Projects.objects.create(user=self.source, name="Empty project", status="archived", context=context)
        subproject = SubProjects.objects.create(user=self.source, parent_project=project, name="Plan", completed_at=at)
        session = Sessions.objects.create(user=self.source, project=project, start_time=at,
                                          end_time=at + timedelta(hours=1), note="**Finished** the plan")
        SessionSubproject.objects.create(session=session, subproject=subproject, allocation_bp=7500)
        ProjectReading.objects.create(project=project, session=session, value=42)
        Sessions.objects.create(user=self.source, project=project, start_time=at)
        commitment = Commitment.objects.create(user=self.source, project=project, target=30, start_date=at.date())
        revision = CommitmentRevision.objects.create(
            commitment=commitment, effective_from_instant=at, status=CommitmentRevision.STATUS_ACTIVE, aggregation_type="project",
            target_id=project.pk, target_name=project.name, commitment_type="time", cadence="weekly",
            target_value=30, start_date=at.date(), timezone="UTC",
        )
        CommitmentPeriod.objects.create(
            commitment=commitment, revision=revision, period_start=at, period_end=at + timedelta(days=7),
            session_count=1, balance_out=30, closed_at=at + timedelta(days=7),
        )
        CommitmentAdjustment.objects.create(
            commitment=commitment, seq=0, kind="manual", amount=15, effective_at=at, reason="Carryover",
        )
        profile = self.source.profile
        profile.timezone = "Africa/Johannesburg"
        profile.active_context = context
        profile.openai_api_key_enc = b"example-ciphertext"
        picture = io.BytesIO()
        Image.new("RGB", (4, 4), "green").save(picture, format="PNG")
        profile.image.save("backup-test.png", ContentFile(picture.getvalue()), save=False)
        profile.save()
        NotificationPreference.objects.create(user=self.source, weekly_review_enabled=True)
        reminder = ScheduledReminder.objects.create(
            user=self.source, project=project, message="Record the review", cadence="weekly", timezone="UTC",
            anchor_date=at.date(), anchor_time=at.time(), next_fire_at=at + timedelta(days=7),
        )
        reminder.subprojects.add(subproject)
        token = Token.objects.create(user=self.source).key
        chat = LLMChat.objects.create(
            user=self.source, title="Project discussion", model="example",
            filters={"include_projects": [str(project.pk)]},
        )
        message = LLMMessage.objects.create(chat=chat, role="user", content="What changed?", metadata={
            "model": "example", "sources": [{"title": "Retained title"}],
        })
        attachment = create_attachment(self.source, SimpleUploadedFile("draft.txt", b"An attached draft."))
        attachment.message = message
        attachment.save(update_fields=["message"])

        data = self.download(files=True)
        self.assertNotIn(token.encode(), data)
        with ZipFile(io.BytesIO(data)) as archive:
            manifest = archive.read("manifest.json")
        self.assertEqual(json.loads(manifest)["version"], VERSION)
        self.assertNotIn(b"example-ciphertext", manifest)
        self.assertNotIn(token.encode(), manifest)
        preview = self.preview(data)
        self.assertTrue(preview["can_restore"], preview)
        self.assertFalse(preview["same_account"])
        self.assertEqual(preview["counts"]["insight_attachments"]["add"], 1)
        self.assertFalse(Sessions.objects.filter(user=self.destination).exists())

        response = self.submit("restore", data, preview["preview_token"])
        self.assertEqual(response.status_code, 200, response.data)
        restored = Sessions.objects.get(user=self.destination)
        self.assertEqual((restored.uuid, restored.note), (session.uuid, session.note))
        self.assertEqual(restored.subproject_links.get().allocation_bp, 7500)
        self.assertEqual(restored.project.due_date, at.date())
        self.assertEqual(restored.subproject_links.get().subproject.completed_at, at)
        self.assertEqual(restored.project.readings.get().session, restored)
        self.assertEqual(restored.project.readings.get().value, 42)
        self.assertEqual(Projects.objects.get(user=self.destination, name="Empty project").status, "archived")
        self.assertEqual(Tag.objects.get(user=self.destination, name="Unused").color, "#558833")
        self.assertEqual(restored.project.context.description, "Deep work")
        self.destination.profile.refresh_from_db()
        self.assertEqual(self.destination.profile.active_context, restored.project.context)
        self.assertEqual(self.destination.profile.timezone, profile.timezone)
        self.assertIsNone(self.destination.profile.openai_api_key_enc)
        with self.destination.profile.image.open("rb") as file:
            self.assertEqual(file.read(), picture.getvalue())
        self.assertTrue(NotificationPreference.objects.get(user=self.destination).weekly_review_enabled)
        copied_schedule = ScheduledReminder.objects.get(user=self.destination)
        self.assertEqual(copied_schedule.project, restored.project)
        self.assertEqual(copied_schedule.subprojects.get().name, subproject.name)
        self.assertIsNotNone(copied_schedule.next_fire_at)
        ledger = Commitment.objects.get(user=self.destination)
        self.assertEqual(ledger.period_rows.get().balance_out, 30)
        self.assertEqual(ledger.adjustments.get().amount, 15)
        self.assertEqual(ledger.revisions.get().target_id, restored.project.pk)
        copied_chat = LLMChat.objects.get(user=self.destination)
        self.assertEqual(copied_chat.filters["include_projects"], [str(restored.project.pk)])
        copied_message = copied_chat.messages.get()
        self.assertEqual(copied_message.metadata["model"], "example")
        with copied_message.attachments.get().file.open("rb") as file:
            self.assertEqual(file.read(), b"An attached draft.")

        repeated = self.submit("restore", data, preview["preview_token"])
        self.assertEqual(repeated.status_code, 200, repeated.data)
        self.assertEqual(repeated.data["restored"], 0)
        self.assertTrue(self.preview(data)["can_restore"])

    def test_conflict_blocks_restore_and_preview_cannot_be_reused_for_other_account(self):
        Projects.objects.create(user=self.source, name="Overlapping", description="Backup")
        Projects.objects.create(user=self.source, name="Would be added")
        data = self.download()
        preview = self.preview(data)
        other = self.submit("restore", data, preview["preview_token"], user=self.source)
        self.assertEqual(other.status_code, 409, other.data)
        Projects.objects.create(user=self.destination, name="Overlapping", description="Keep this")
        report = self.preview(data)
        self.assertFalse(report["can_restore"])
        self.assertEqual(report["counts"]["projects"]["conflict"], 1)
        response = self.submit("restore", data, preview["preview_token"])
        self.assertEqual(response.status_code, 409, response.data)
        self.assertFalse(Projects.objects.filter(user=self.destination, name="Would be added").exists())

    def test_invalid_manifest_and_zip_members_are_rejected(self):
        data = self.download()
        with ZipFile(io.BytesIO(data)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        manifest["source"]["account_id"] = "invalid UUID"
        for name in ["manifest.json", "../manifest.json"]:
            buffer = io.BytesIO()
            with ZipFile(buffer, "w") as archive:
                archive.writestr(name, json.dumps(manifest))
            response = self.submit("preview", buffer.getvalue())
            self.assertEqual(response.status_code, 400, response.data)

    def test_recovery_command_upgrades_pre_plan_v1(self):
        recovered = self.recover(fixture_zip(v1_manifest(plans=False)))
        self.assertEqual(Sessions.objects.get(user=recovered).project.metric_kind, "latest")
        self.assertFalse(NotificationPreference.objects.get(user=recovered).weekly_review_email)

    def test_recovery_command_previews_creates_account_and_replays(self):
        Projects.objects.create(user=self.source, name="Archived work", status="archived")
        recovered = self.recover(self.download())
        self.assertEqual(Projects.objects.get(user=recovered, name="Archived work").status, "archived")

    def recover(self, data):
        with TemporaryDirectory() as directory:
            archive = Path(directory) / "backup.zip"
            archive.write_bytes(data)
            args = ("recovering", str(archive), "--create-user", "recovery@example.test")
            preview = io.StringIO()
            call_command("restore_account_backup", *args, stdout=preview)
            self.assertIn("Preview only", preview.getvalue())
            self.assertFalse(User.objects.filter(username="recovering").exists())

            call_command("restore_account_backup", *args, "--apply", stdout=io.StringIO())
            recovered = User.objects.get(username="recovering")
            self.assertFalse(recovered.has_usable_password())

            repeated = io.StringIO()
            call_command("restore_account_backup", *args, "--apply", stdout=repeated)
            self.assertIn("Restored 0 record(s)", repeated.getvalue())
            self.assertEqual(archive.read_bytes(), data)
            return recovered
