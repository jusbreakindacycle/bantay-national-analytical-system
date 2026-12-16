"""Pure deterministic policy contract. No model or network calls are permitted here."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

POLICY_VERSION = "1.0.0"
SYNTHETIC_RECORD_READ = "synthetic.record.read"


@dataclass(frozen=True, slots=True)
class ActorContext:
    actor_id: str
    role: str
    is_active: bool
    is_synthetic: bool


@dataclass(frozen=True, slots=True)
class SourceContext:
    source_id: str
    classification: str
    status: str
    permitted_purposes: tuple[str, ...]
    available_fields: tuple[str, ...]
    is_synthetic: bool


@dataclass(frozen=True, slots=True)
class MatterContext:
    matter_id: str
    status: str
    purpose_code: str
    legal_basis_reference: str
    authorized_actor_ids: tuple[str, ...]
    allowed_actions: tuple[str, ...]
    allowed_resource_ids: tuple[str, ...]
    allowed_source_ids: tuple[str, ...]
    allowed_fields: tuple[str, ...]
    expires_at: datetime
    is_synthetic: bool


@dataclass(frozen=True, slots=True)
class PolicyInput:
    environment: str
    actor: ActorContext | None
    matter: MatterContext | None
    source: SourceContext | None
    requested_fields: tuple[str, ...]
    action: str
    resource_id: str
    purpose_code: str
    legal_basis_reference: str
    requested_at: datetime


@dataclass(frozen=True, slots=True)
class PolicyResult:
    decision: Literal["allow", "deny"]
    reason_code: str
    policy_version: str = POLICY_VERSION

    @property
    def allowed(self) -> bool:
        return self.decision == "allow"


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def evaluate_policy(request: PolicyInput) -> PolicyResult:
    """Allow only a fully scoped, active, synthetic analyst request."""
    checks: tuple[tuple[bool, str], ...] = (
        (request.environment == "synthetic", "environment_not_synthetic"),
        (request.actor is not None, "actor_unrecognized"),
        (request.actor.is_synthetic if request.actor else False, "actor_not_synthetic"),
        (request.actor.is_active if request.actor else False, "actor_inactive"),
        (request.actor.role == "analyst" if request.actor else False, "role_not_permitted"),
        (request.matter is not None, "matter_not_found"),
        (request.matter.is_synthetic if request.matter else False, "matter_not_synthetic"),
        (request.matter.status == "approved" if request.matter else False, "matter_not_approved"),
        (
            _utc(request.matter.expires_at) > _utc(request.requested_at)
            if request.matter
            else False,
            "matter_expired",
        ),
        (
            request.actor.actor_id in request.matter.authorized_actor_ids
            if request.actor and request.matter
            else False,
            "actor_not_assigned",
        ),
        (
            request.purpose_code == request.matter.purpose_code if request.matter else False,
            "purpose_mismatch",
        ),
        (
            request.legal_basis_reference == request.matter.legal_basis_reference
            if request.matter
            else False,
            "legal_basis_mismatch",
        ),
        (
            request.action in request.matter.allowed_actions if request.matter else False,
            "action_not_allowed",
        ),
        (
            request.resource_id in request.matter.allowed_resource_ids if request.matter else False,
            "resource_out_of_scope",
        ),
        (request.source is not None, "source_not_found"),
        (request.source.is_synthetic if request.source else False, "source_not_synthetic"),
        (
            request.source.classification == "synthetic" if request.source else False,
            "source_classification_not_synthetic",
        ),
        (
            request.source.status == "enabled" if request.source else False,
            "source_disabled",
        ),
        (
            request.source.source_id in request.matter.allowed_source_ids
            if request.source and request.matter
            else False,
            "source_out_of_scope",
        ),
        (
            request.purpose_code in request.source.permitted_purposes if request.source else False,
            "source_purpose_not_permitted",
        ),
        (bool(request.requested_fields), "fields_required"),
        (
            len(set(request.requested_fields)) == len(request.requested_fields),
            "duplicate_requested_fields",
        ),
        (
            all(field in request.matter.allowed_fields for field in request.requested_fields)
            if request.matter
            else False,
            "field_out_of_scope",
        ),
        (
            all(field in request.source.available_fields for field in request.requested_fields)
            if request.source
            else False,
            "field_not_available_from_source",
        ),
    )
    for passed, reason_code in checks:
        if not passed:
            return PolicyResult(decision="deny", reason_code=reason_code)
    return PolicyResult(decision="allow", reason_code="authorized")
