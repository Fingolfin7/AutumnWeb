from __future__ import annotations

from copy import deepcopy
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from core.commitments import (
    FILTER_FIELDS,
    _active_revisions,
    _ensure_ledger_initialized,
    _revision_period_bounds,
    _snapshot_ids,
    current_balance,
    recompute_commitment,
    snapshot_commitment_definition,
)
from core.models import (
    Commitment,
    CommitmentAdjustment,
    CommitmentRevision,
)
from core.services.sessions import StaleVersionError


TARGET_FIELDS = ("project", "subproject", "context", "tag")
RESTART_FIELDS = {
    "aggregation_type",
    *TARGET_FIELDS,
    "commitment_type",
    "period",
    "start_date",
    "timezone",
}
NEXT_BOUNDARY_FIELDS = {
    "target",
    "max_balance",
    "min_balance",
    "banking_enabled",
    *FILTER_FIELDS,
}
IMMEDIATE_FIELDS = {"active", "notifications_enabled"}
ALLOWED_FIELDS = RESTART_FIELDS | NEXT_BOUNDARY_FIELDS | IMMEDIATE_FIELDS
# Stored on the commitment itself.
SCALAR_FIELDS = ALLOWED_FIELDS - {*FILTER_FIELDS, "timezone"}


class CommitmentRestartRequired(ValidationError):
    pass


def _profile_timezone(user) -> str:
    name = getattr(getattr(user, "profile", None), "timezone", None)
    try:
        ZoneInfo(name or settings.TIME_ZONE)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return settings.TIME_ZONE
    return name or settings.TIME_ZONE


def _check_fields(changes):
    unknown = set(changes) - ALLOWED_FIELDS
    if unknown:
        raise ValidationError(
            "Unknown commitment fields: " + ", ".join(sorted(unknown)) + "."
        )


def _validate_owned(objects, user, field):
    for obj in objects:
        if obj.user_id != user.pk:
            raise ValidationError(f"{field} entries must belong to the same user.")


def _snapshot_filter(objects):
    return [
        {"id": obj.pk, "name": obj.name}
        for obj in sorted(objects, key=lambda obj: obj.pk)
    ]


def _validate_balances(min_balance, max_balance):
    if min_balance > max_balance:
        raise ValidationError("Min balance cannot be greater than max balance.")
    if min_balance > 0:
        raise ValidationError("Min balance must be zero or negative.")


def _validate_target(target):
    if not isinstance(target, int) or isinstance(target, bool) or target <= 0:
        raise ValidationError("target must be a positive integer.")


class CommitmentEditService:
    @staticmethod
    @transaction.atomic
    def create(user, definition):
        _check_fields(definition)
        now = timezone.now()
        timezone_name = definition.get("timezone", _profile_timezone(user))
        try:
            zone = ZoneInfo(timezone_name)
        except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
            raise ValidationError("timezone must be a valid IANA timezone.") from exc

        commitment = Commitment(
            user=user,
            start_date=now.astimezone(zone).date(),
            ledger_start_at=now,
            needs_recompute=True,
        )
        for field in SCALAR_FIELDS.intersection(definition):
            setattr(commitment, field, definition[field])
        _validate_target(commitment.target)
        _validate_balances(commitment.min_balance, commitment.max_balance)
        commitment.full_clean()
        commitment.save()

        for field in FILTER_FIELDS:
            values = definition.get(field, [])
            _validate_owned(values, user, field)
            getattr(commitment, field).set(values)

        snapshot = snapshot_commitment_definition(commitment)
        snapshot["timezone"] = timezone_name
        CommitmentRevision.objects.create(
            commitment=commitment,
            effective_from_instant=now,
            status=CommitmentRevision.STATUS_ACTIVE,
            **snapshot,
        )
        return commitment

    @staticmethod
    @transaction.atomic
    def edit(commitment_id, *, user, changes: dict, expected_version=None):
        _check_fields(changes)
        commitment = Commitment.objects.select_for_update().get(
            pk=commitment_id, user=user
        )
        if expected_version is not None and commitment.version != expected_version:
            raise StaleVersionError(commitment)
        now = timezone.now()
        active_revision = _ensure_ledger_initialized(commitment)
        pending = commitment.revisions.filter(
            status=CommitmentRevision.STATUS_PENDING
        ).first()

        changed_restart = []
        for field in RESTART_FIELDS.intersection(changes):
            source = active_revision if field == "timezone" else commitment
            if getattr(source, field) != changes[field]:
                changed_restart.append(field)

        if changes.get("active") is True and not commitment.active:
            changed_restart.append("active")

        if changed_restart:
            fields = ", ".join(sorted(changed_restart))
            raise CommitmentRestartRequired(
                f"Changing {fields} requires the restart operation."
            )

        source = pending or active_revision
        next_changes = {}
        for field in NEXT_BOUNDARY_FIELDS.intersection(changes):
            proposed = changes[field]
            if field in FILTER_FIELDS:
                _validate_owned(proposed, user, field)
                current = _snapshot_ids(source, field)
                changed = current != sorted(obj.pk for obj in proposed)
            else:
                current = getattr(source, "target_value" if field == "target" else field)
                changed = current != proposed
            if changed:
                next_changes[field] = proposed

        if next_changes:
            revision_values = {
                "generation": commitment.generation,
                "aggregation_type": source.aggregation_type,
                "target_id": source.target_id,
                "target_name": source.target_name,
                "filters_snapshot": deepcopy(source.filters_snapshot),
                "commitment_type": source.commitment_type,
                "cadence": source.cadence,
                "target_value": source.target_value,
                "banking_enabled": source.banking_enabled,
                "max_balance": source.max_balance,
                "min_balance": source.min_balance,
                "start_date": source.start_date,
                "timezone": source.timezone,
            }
            for field, value in next_changes.items():
                if field in FILTER_FIELDS:
                    revision_values["filters_snapshot"][field] = _snapshot_filter(value)
                elif field == "target":
                    revision_values["target_value"] = value
                else:
                    revision_values[field] = value
            _validate_balances(
                revision_values["min_balance"], revision_values["max_balance"]
            )
            _validate_target(revision_values["target_value"])
            _, effective_from = _revision_period_bounds(active_revision, now)
            if pending is None:
                pending = CommitmentRevision.objects.create(
                    commitment=commitment,
                    effective_from_instant=effective_from,
                    status=CommitmentRevision.STATUS_PENDING,
                    **revision_values,
                )
            else:
                for field, value in revision_values.items():
                    setattr(pending, field, value)
                pending.effective_from_instant = effective_from
                pending.save(
                    update_fields=[*revision_values, "effective_from_instant"]
                )

        for field in IMMEDIATE_FIELDS.intersection(changes):
            setattr(commitment, field, changes[field])
        commitment.version += 1
        commitment.needs_recompute = True
        commitment.save(update_fields=[*IMMEDIATE_FIELDS, "version", "needs_recompute"])
        return commitment

    @staticmethod
    @transaction.atomic
    def restart(
        commitment_id,
        *,
        user,
        keep_balance: bool,
        changes: dict,
        expected_version=None,
    ):
        _check_fields(changes)
        commitment = Commitment.objects.select_for_update().get(
            pk=commitment_id, user=user
        )
        if expected_version is not None and commitment.version != expected_version:
            raise StaleVersionError(commitment)
        if (
            "commitment_type" in changes
            and changes["commitment_type"] != commitment.commitment_type
            and "target" not in changes
        ):
            raise ValidationError(
                "target is required when changing commitment_type because "
                "target values use commitment-specific units."
            )
        now = timezone.now()
        current_revision = _active_revisions(commitment).last()

        commitment.revisions.filter(
            status=CommitmentRevision.STATUS_PENDING
        ).delete()
        if commitment.active:
            recompute_commitment(commitment)
            commitment.refresh_from_db()

        latest_balance = current_balance(commitment)

        if "aggregation_type" in changes:
            new_aggregation = changes["aggregation_type"]
            for field in TARGET_FIELDS:
                if field != new_aggregation and field not in changes:
                    setattr(commitment, field, None)

        for field in SCALAR_FIELDS.intersection(changes):
            setattr(commitment, field, changes[field])

        _validate_balances(commitment.min_balance, commitment.max_balance)
        _validate_target(commitment.target)
        commitment.generation += 1
        commitment.ledger_start_at = now
        commitment.__dict__.pop("_current_balance", None)
        commitment.needs_recompute = True
        commitment.version += 1
        commitment.full_clean()
        commitment.save()

        for field in FILTER_FIELDS:
            if field in changes:
                values = changes[field]
                _validate_owned(values, user, field)
                getattr(commitment, field).set(values)

        timezone_name = changes.get(
            "timezone",
            current_revision.timezone if current_revision else _profile_timezone(user),
        )
        try:
            ZoneInfo(timezone_name)
        except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
            raise ValidationError("timezone must be a valid IANA timezone.") from exc

        snapshot = snapshot_commitment_definition(commitment)
        snapshot["timezone"] = timezone_name
        CommitmentRevision.objects.create(
            commitment=commitment,
            effective_from_instant=now,
            status=CommitmentRevision.STATUS_ACTIVE,
            **snapshot,
        )

        if keep_balance:
            next_seq = (
                commitment.adjustments.order_by("-seq")
                .values_list("seq", flat=True)
                .first()
                or 0
            ) + 1
            CommitmentAdjustment.objects.create(
                commitment=commitment,
                seq=next_seq,
                kind=CommitmentAdjustment.KIND_RESTART_CARRY,
                amount=latest_balance,
                effective_at=now,
                reason="Balance carried into commitment restart",
            )
        return commitment
