"""Forward-only migrations of the parsed account ZIP, before record validation."""

from core.services.backup_records import BackupError


def _v1_to_v2(records):
    # Three layouts shipped as v1. The readings section arrived together
    # with all plan fields (0063). The three email fields shipped together
    # later, even though their database migrations were separate (0064/65).
    pre_plan = "project_readings" not in records
    preferences = records.get("notification_preferences")
    if not isinstance(preferences, list) or len(preferences) != 1 or not isinstance(preferences[0], dict):
        raise BackupError("Invalid list of notification_preferences records.")
    preference = preferences[0]
    email_defaults = {
        "weekly_review_email": False,
        "weekly_recap_model": "gpt-6-luna",
        "weekly_recap_effort": "medium",
    }
    if preference.keys().isdisjoint(email_defaults):
        preference.update(email_defaults)
    elif pre_plan:
        raise BackupError("Inconsistent version 1 backup fields.")
    # A partial group stays incomplete and fails strict validation.
    if not pre_plan:
        return

    records["project_readings"] = []
    for section, defaults in {
        "projects": {
            "due_date": None, "estimate_minutes": None, "metric_name": "", "metric_unit": "",
            "metric_kind": "latest", "metric_start": None, "metric_target": None,
        },
        "subprojects": {"completed_at": None},
    }.items():
        rows = records.get(section)
        if not isinstance(rows, list):
            raise BackupError(f"Invalid list of {section} records.")
        for row in rows:
            if not isinstance(row, dict) or not row.keys().isdisjoint(defaults):
                raise BackupError("Inconsistent version 1 backup fields.")
            row.update(defaults)


def _v2_to_v3(records):
    if "session_media" in records:
        raise BackupError("Unexpected media in a legacy backup.")
    records["session_media"] = []


# Entry N-1 upgrades version N to N+1. Append only. See docs/account-backups.md.
MIGRATIONS = (_v1_to_v2, _v2_to_v3)
VERSION = 1 + len(MIGRATIONS)


def migrate_manifest(manifest):
    """Upgrade the reader's private JSON tree in place, never the archive."""
    records = manifest["records"]
    if not isinstance(records, dict):
        raise BackupError("Expected backup record sections.")
    for migrate in MIGRATIONS[manifest["version"] - 1:]:
        migrate(records)
        manifest["version"] += 1
