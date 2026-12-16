"""Deterministic policy evaluation and atomic decision/audit persistence."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy.orm import Session

from bantay.audit.ledger import append_authorization_event
from bantay.authorization.policy import (
    POLICY_VERSION,
    SYNTHETIC_RECORD_READ,
    ActorContext,
    MatterContext,
    PolicyInput,
    PolicyResult,
    SourceContext,
    evaluate_policy,
)
from bantay.models import PolicyDecision, SyntheticActor, SyntheticMatter, SyntheticSource


class AuditPersistenceError(RuntimeError):
    """Raised when the decision and matching audit event cannot be committed."""


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def authorize_and_record(
    session: Session,
    *,
    environment: str,
    actor_id: str | None,
    matter_id: str,
    resource_id: str,
    source_id: str,
    requested_fields: tuple[str, ...],
    purpose_code: str,
    legal_basis_reference: str,
    correlation_id: str,
) -> tuple[str, PolicyResult]:
    actor = (
        session.get(SyntheticActor, actor_id) if actor_id and environment == "synthetic" else None
    )
    matter = session.get(SyntheticMatter, matter_id)
    source = session.get(SyntheticSource, source_id)
    actor_context = (
        ActorContext(
            actor_id=actor.actor_id,
            role=actor.role,
            is_active=actor.is_active,
            is_synthetic=actor.is_synthetic,
        )
        if actor
        else None
    )
    matter_context = (
        MatterContext(
            matter_id=matter.matter_id,
            status=matter.status,
            purpose_code=matter.purpose_code,
            legal_basis_reference=matter.legal_basis_reference,
            authorized_actor_ids=tuple(matter.authorized_actor_ids),
            allowed_actions=tuple(matter.allowed_actions),
            allowed_resource_ids=tuple(matter.allowed_resource_ids),
            allowed_source_ids=tuple(matter.allowed_source_ids),
            allowed_fields=tuple(matter.allowed_fields),
            expires_at=_utc(matter.expires_at),
            is_synthetic=matter.is_synthetic,
        )
        if matter
        else None
    )
    source_context = (
        SourceContext(
            source_id=source.source_id,
            classification=source.classification,
            status=source.status,
            permitted_purposes=tuple(source.permitted_purposes),
            available_fields=tuple(source.available_fields),
            is_synthetic=source.is_synthetic,
        )
        if source
        else None
    )
    now = datetime.now(UTC)
    result = evaluate_policy(
        PolicyInput(
            environment=environment,
            actor=actor_context,
            matter=matter_context,
            source=source_context,
            requested_fields=requested_fields,
            action=SYNTHETIC_RECORD_READ,
            resource_id=resource_id,
            purpose_code=purpose_code,
            legal_basis_reference=legal_basis_reference,
            requested_at=now,
        )
    )
    actor_identifier = actor_id or "anonymous"
    decision_id = str(uuid4())
    decision = PolicyDecision(
        decision_id=decision_id,
        actor_id=actor_identifier,
        actor_role=actor.role if actor else None,
        action=SYNTHETIC_RECORD_READ,
        resource_id=resource_id,
        matter_id=matter_id,
        source_id=source_id,
        requested_fields=list(requested_fields),
        purpose_code=purpose_code,
        legal_basis_reference=legal_basis_reference,
        allowed=result.allowed,
        reason_code=result.reason_code,
        policy_version=POLICY_VERSION,
        correlation_id=correlation_id,
        decided_at=now,
    )
    session.add(decision)
    try:
        append_authorization_event(
            session,
            policy_decision_id=decision_id,
            actor_id=actor_identifier,
            action=SYNTHETIC_RECORD_READ,
            resource_id=resource_id,
            matter_id=matter_id,
            source_id=source_id,
            requested_fields=list(requested_fields),
            decision=result.decision,
            reason_code=result.reason_code,
            policy_version=POLICY_VERSION,
            correlation_id=correlation_id,
        )
        session.commit()
    except Exception as exc:
        session.rollback()
        raise AuditPersistenceError("Policy decision and audit event were not committed.") from exc
    return decision_id, result
