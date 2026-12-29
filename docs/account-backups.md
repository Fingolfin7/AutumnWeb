# Account backup compatibility

The integer `version` in `manifest.json` describes the account ZIP. It is independent of Django migrations, record revision numbers and the CLI JSON import format. New exports use version 3. Older installations reject newer formats.

The website and `restore_account_backup` both call `validate_backup` for preview and apply. The archive reader checks the ZIP envelope, JSON and supported version. The migration chain upgrades the parsed records in memory. Strict validation then checks the current schema, references, assets and membership before conflict detection. The report uses the upgraded version. The preview token remains bound to the exact uploaded bytes.

## Version 3 session originals

The new session_media section references completed sessions. Each row has an independent portable ID, upload UUID, caption, MIME type, size, duration in milliseconds, transcription flag and a checksummed original at `assets/session_media/<id>/file`. Editable transcripts are in the session note. The archive is self-contained and includes originals even with Insights disabled. Protect the ZIP as private data. CLI JSON exports remain text only.

Versions 1 and 2 migrate to an empty media section. Supplying that section in a legacy archive is invalid. The web preview and command validate membership, decoded content, duration, references and destination quotas. Both recompute permissions on apply. New images and audio require their respective operator grants. Restoring existing text never calls a transcription provider. Usage ledgers and grants stay local to the destination.

For a new account with media, create the destination user first and enable the required [session media permissions](session-media.md). A fresh `--create-user` has no grants. Preview with `python manage.py restore_account_backup USER ARCHIVE.zip` and repeat with `--apply` after reviewing the counts. No source bucket access is required. Fresh storage paths are allocated on restore and cleaned on failure. Replaying a matching archive adds nothing.

## Version 1 layouts

| What the exporter wrote | What restore adds |
| --- | --- |
| Before project plans | An empty `project_readings` section, null due date, estimate, metric start, metric target and subproject completion, empty metric name and unit, metric kind `latest`, and the email settings below |
| Project plans and readings, before weekly email settings | `weekly_review_email=false`, `weekly_recap_model="gpt-6-luna"`, `weekly_recap_effort="medium"` |
| Project plans, readings and all three email settings | No record changes |

The exporter introduced all three email fields together. Partial groups and mixed layouts are invalid. An older archive cannot recover values its exporter omitted. Version 2 requires every pre-media section and field, including empty lists and nullable fields.

## Changing the record schema

1. Change the export and validation code together. Check `SECTIONS` in `core/services/backup_records.py`, custom fields in `account_backup.py` and model changes that affect decoding, including choices, nullability and validators.
2. For each new wire format, append a function such as `_v2_to_v3(records)` to `MIGRATIONS` in `core/services/backup_migrations.py`. The chain length sets the export version. Keep released steps intact. Each step receives untrusted JSON and upgrades exactly one version. Validate the input shape before replacing or removing fields. Raise `BackupError` on ambiguous data. Preserve explicit values and unknown keys for strict validation. Use fixed historical defaults and avoid model defaults, database queries, clocks and random IDs.
3. If the ZIP envelope or asset layout changes, handle the old and new envelopes explicitly in `backup_archive.py`. Keep size, membership, path and checksum checks against the original archive.
4. Add a synthetic `core/testdata/account-backup-vN.json` containing a row in every section. Use the fictional data from `test_round_trip_and_replay` and the matching asset bytes in `fixture_zip`. Keep older fixtures unchanged. Add cases for migrated values, explicit values, invalid input and replay. Never commit a personal backup.
5. Run `python manage.py test core.test_account_backup`. Each frozen manifest must still upgrade and validate. A new required field or section without a migration breaks this check even when a fresh export round-trips successfully.
