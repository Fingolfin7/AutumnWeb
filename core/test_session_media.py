import io
import json
import wave
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command, CommandError
from django.test import TransactionTestCase
from django.utils import timezone
from PIL import Image

from core import test_account_backup as backups
from core.models import MediaAccess, Projects, Sessions, SessionMedia
from core.services.recommendation_usage import usage_summary
from core.services.sessions import SessionMutationService
from core.services.session_media import inspect_media
from llm_insights.session_context import encode_session_data


def wav(seconds=1, extra=0):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", ""))
        file.writeframes(bytes(2 * (16000 * seconds + extra)))
    return stream.getvalue()


def picture():
    stream = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(stream, "PNG")
    return stream.getvalue()


def change(data, mutate):
    result = io.BytesIO()
    with ZipFile(io.BytesIO(data)) as original, ZipFile(result, "w") as archive:
        files = {path: original.read(path) for path in original.namelist()}
        manifest = json.loads(files.pop("manifest.json"))
        mutate(manifest["records"]["session_media"][0], files)
        archive.writestr("manifest.json", json.dumps(manifest))
        for path, content in files.items():
            archive.writestr(path, content)
    return result.getvalue()


class MediaTests(TransactionTestCase):
    download = backups.AccountBackupTests.download
    submit = backups.AccountBackupTests.submit
    preview = backups.AccountBackupTests.preview

    def setUp(self):
        backups.AccountBackupTests.setUp(self)
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(self.settings(PRIVATE_MEDIA_ROOT=self.root, SEMANTIC_SYNC_ON_WRITE=False))
        self.api.force_authenticate(self.source)
        self.project = Projects.objects.create(user=self.source, name="Birds")
        self.session = self.create("Original")
        self.access = MediaAccess.objects.create(user=self.source)

    def create(self, note):
        return Sessions.objects.create(user=self.source, project=self.project, note=note,
                                       start_time=timezone.now() - timedelta(hours=1), end_time=timezone.now())

    def upload(self, raw, session=None, **options):
        url = f"/api/v2/sessions/{(session or self.session).uuid}/media/"
        return self.api.post(url, {"request_id": str(uuid4()), "file": SimpleUploadedFile("test", raw),
                                   **options}, format="multipart")

    def enable(self):
        self.access.audio = self.access.images = self.access.transcription = True
        self.access.save()
        self.source.profile.ai_features_enabled = True
        self.source.profile.set_api_key("openai", "fake")
        self.source.profile.save()

    def test_limits_access_replay_and_undo(self):
        self.assertEqual(self.upload(picture()).status_code, 403)
        self.assertEqual(self.upload(wav()).status_code, 403)
        self.assertEqual(self.upload(wav(), mode="text").status_code, 403)
        self.enable()
        job = str(uuid4())
        for _ in range(2):
            self.assertEqual(self.upload(wav(120), request_id=job).status_code, 200)
        for raw in [wav(120, 1), b"fake", wav()[:-2], b"<svg></svg>"]:
            self.assertEqual(self.upload(raw).status_code, 400)
        with self.assertRaises(ValueError):
            inspect_media(bytes(8 * 1024**2 + 1))
        item = SessionMedia.objects.get()
        self.assertEqual(item.duration_ms, 120000)
        self.access.audio = False
        self.access.save()
        path = f"/api/v2/session-media/{item.pk}/"
        self.assertEqual(self.api.get(path + "file/").content, wav(120))
        self.api.force_authenticate(self.destination)
        for response in (self.api.get(path), self.api.delete(path), self.api.get(path + "file/"),
                         self.api.post(path, {}, format="json")):
            self.assertEqual(response.status_code, 404)
        self.session.delete()
        item.refresh_from_db()
        self.assertIsNone(item.session)
        session = SessionMutationService.create_session(user=self.source, project=self.project,
            start_time=self.session.start_time, end_time=self.session.end_time, uuid=self.session.uuid)
        item.refresh_from_db()
        self.assertEqual(item.session, session)
        session.delete()
        SessionMedia.objects.update(detached_at=timezone.now() - timedelta(days=2))
        call_command("session_media_access", "--purge-detached", stdout=io.StringIO())
        self.assertFalse(item.file.storage.exists(item.file.name))

    @patch("openai.OpenAI")
    def test_failure_retry_usage_later_and_text_only(self, client):
        self.enable()
        send = client.return_value.__enter__.return_value.audio.transcriptions.create
        send.side_effect = TimeoutError()
        job = str(uuid4())
        self.assertEqual(self.upload(wav(), request_id=job, mode="both").status_code, 400)
        item = SessionMedia.objects.get()
        self.assertFalse(item.transcribed)
        self.assertTrue(item.file.storage.exists(item.file.name))
        send.side_effect = None
        send.return_value.text = "Goldfinch"
        for _ in range(2):
            self.assertEqual(self.upload(wav(), request_id=job, mode="both").status_code, 200)
        self.assertEqual(send.call_count, 2)
        self.assertEqual(self.upload(wav(), mode="text").status_code, 200)
        self.assertEqual(SessionMedia.objects.count(), 1)
        self.assertEqual(self.upload(wav()).status_code, 200)
        clip = SessionMedia.objects.latest("id")
        self.assertEqual(send.call_count, 3)
        response = self.api.post(f"/api/v2/session-media/{clip.pk}/", {"keep_audio": False}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(clip.file.storage.exists(clip.file.name))
        self.session.refresh_from_db()
        self.assertEqual(self.session.note, "Original\n\nGoldfinch\n\nGoldfinch\n\nGoldfinch")
        self.assertEqual(self.api.get("/api/v2/sessions/?search=Goldfinch").data["total"], 1)
        usage = usage_summary(self.source, 7)["transcription"]
        self.assertEqual((usage["jobs"], usage["attempts"], usage["failures"], usage["completed"]), (3, 4, 1, 3))
        self.assertAlmostEqual(usage["minutes"], 0.05)
        self.assertAlmostEqual(usage["estimated_usd"], 0.000225)
        self.assertEqual(usage_summary(self.destination, 7)["transcription"]["jobs"], 0)

    def archive(self):
        self.enable()
        self.assertEqual(self.upload(picture(), caption="Heron").status_code, 200)
        self.assertEqual(self.upload(wav()).status_code, 200)
        SessionMedia.objects.filter(duration_ms__gt=0).update(transcribed=True)
        self.session.note += "\n\nTranscript"
        self.session.save()
        self.assertEqual(self.upload(picture(), self.create(""), caption="Pond").status_code, 200)
        self.create("Text only")
        data = self.download()
        SessionMedia.objects.all().delete()
        self.assertFalse(any(p.is_file() for p in self.root.rglob("*")))
        return data

    def check_restored(self, user):
        mixed = Sessions.objects.get(user=user, note="Original\n\nTranscript")
        image, clip = mixed.media.order_by("pk")
        self.assertEqual((image.caption, Path(image.file.path).read_bytes()), ("Heron", picture()))
        self.assertEqual((clip.duration_ms, Path(clip.file.path).read_bytes(), clip.transcribed), (1000, wav(), True))
        only = Sessions.objects.get(user=user, note="").media.get()
        self.assertEqual((only.caption, Path(only.file.path).read_bytes()), ("Pond", picture()))
        self.assertFalse(Sessions.objects.get(user=user, note="Text only").media.exists())
        context = encode_session_data([mixed], username=user.username)
        self.assertIn("Heron", context)
        self.assertIn("Transcript", context)
        self.assertNotIn(image.file.name, context)
        self.assertFalse(MediaAccess.objects.get(user=user).transcription)

    def test_web_restore_no_bucket_permissions_replay(self):
        data = self.archive()
        self.assertFalse(self.preview(data)["can_restore"])
        grant = MediaAccess.objects.create(user=self.destination, images=True)
        self.assertFalse(self.preview(data)["can_restore"])
        grant.audio = True
        grant.save()
        token = self.preview(data)["preview_token"]
        grant.audio = False
        grant.save()
        self.assertEqual(self.submit("restore", data, token).status_code, 409)
        grant.audio = True
        grant.save()
        for expected in [3, 0]:
            report = self.preview(data)
            self.assertEqual(report["counts"]["session_media"]["add"], expected)
            result = self.submit("restore", data, report["preview_token"])
            self.assertEqual(result.status_code, 200, result.data)
            self.check_restored(self.destination)

    def test_command_preview_apply_and_replay(self):
        data = self.archive()
        path = self.root / "backup.zip"
        path.write_bytes(data)
        def run(*args):
            call_command("restore_account_backup", self.destination.username, str(path), *args,
                         stdout=io.StringIO(), stderr=io.StringIO())
        with self.assertRaises(CommandError):
            run("--apply")
        MediaAccess.objects.create(user=self.destination, images=True, audio=True)
        run()
        self.assertFalse(SessionMedia.objects.exists())
        for _ in range(2):
            run("--apply")
            self.check_restored(self.destination)

    def test_storage_fails_on_second_file_command_rolls_back(self):
        data = self.archive()
        MediaAccess.objects.create(user=self.destination, images=True, audio=True)
        storage = SessionMedia._meta.get_field("file").storage
        original = storage.save
        calls = []

        def write(name, *args, **kwargs):
            calls.append(name)
            if len(calls) == 2:
                raise OSError("Storage unavailable")
            return original(name, *args, **kwargs)

        with TemporaryDirectory() as directory:
            path = Path(directory) / "backup.zip"
            path.write_bytes(data)
            with patch.object(storage, "save", side_effect=write), self.assertRaises(CommandError):
                call_command("restore_account_backup", self.destination.username, str(path), "--apply",
                             stdout=io.StringIO())
        self.assertEqual(len(calls), 2)
        self.assertFalse(any(p.is_file() for p in self.root.rglob("*")))
        self.assertFalse(Projects.objects.filter(user=self.destination).exists())

    @patch("openai.OpenAI")
    def test_independent_gates_and_quotas(self, client):
        self.enable()
        self.access.audio = False
        self.access.save()
        client.return_value.__enter__.return_value.audio.transcriptions.create.return_value.text = "A trill"
        self.assertEqual(self.upload(wav(), mode="both").status_code, 403)
        self.assertEqual(self.upload(wav(), mode="text").status_code, 200)
        self.assertFalse(SessionMedia.objects.exists())
        self.access.transcription = False
        self.access.audio = True
        self.access.save()
        self.assertEqual(self.upload(wav(), mode="text").status_code, 403)
        self.assertEqual(self.upload(wav()).status_code, 200)
        media_id = SessionMedia.objects.get().pk
        self.assertEqual(self.api.post(f"/api/v2/session-media/{media_id}/", {}, format="json").status_code, 403)
        self.assertEqual(client.call_count, 1)
        with patch("core.services.session_media.ACCOUNT_BYTES", 10):
            self.assertEqual(self.upload(picture()).status_code, 400)
        with patch("core.services.session_media.SESSION_COUNT", 1):
            self.assertEqual(self.upload(picture()).status_code, 400)
        self.assertEqual(SessionMedia.objects.count(), 1)

    def test_invalid_files_and_rollback(self):
        data = self.archive()
        MediaAccess.objects.create(user=self.destination, images=True, audio=True)
        def forged(row, files):
            from hashlib import sha256
            raw = b"not a PNG".ljust(row["size"], b"!")
            row["file"]["sha256"] = sha256(raw).hexdigest()
            files[row["file"]["path"]] = raw

        for mutate in [
            forged,
            lambda row, files: files.pop(row["file"]["path"]),
            lambda row, files: files.update({row["file"]["path"]: bytes(row["size"])}),
            lambda row, files: files.update({"../escape": b"test"}),
            lambda row, files: row.update(duration_ms=120001),
            lambda row, files: row.update(session=None),
            lambda row, files: row.update(images=True),
        ]:
            bad = change(data, mutate)
            self.assertEqual(self.submit("preview", bad).status_code, 400)
            self.assertEqual(self.submit("restore", bad, "invalid").status_code, 400)
        token = self.preview(data)["preview_token"]
        def fail_after_storage(plan, section, adding):
            if section == "session_media":
                raise backups.BackupError("abort")

        with patch("core.services.account_backup.RestorePlan._write_links", autospec=True,
                   side_effect=fail_after_storage):
            self.assertEqual(self.submit("restore", data, token).status_code, 400)
        self.assertFalse(Sessions.objects.filter(user=self.destination).exists())
        self.assertFalse(any(p.is_file() for p in self.root.rglob("*")))
