"""Hash-chained audit event persistence; not independent audit custody."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from bantay.models import AuditChainHead, AuditEvent

GENESIS_HASH = hashlib.sha256(b"BANTAY_SYNTHETIC_AUDIT_CHAIN_V1").hexdigest()
LEGACY_SCOPE_MARKER = "SYNTHETIC_LEGACY_UNSCOPED"


def _payload(
    *,
    sequence: int,
    policy_decision_id: str,
    event_type: str,
    actor_id: str,
    action: str,
    resource_id: str,
    matter_id: str,
    source_id: str,
    requested_fields: list[str],
    decision: str,
    reason_code: str,
    policy_version: str,
    correlation_id: str,
    occurred_at: datetime,
) -> dict[str, object]:
    timestamp = (
        occurred_at.replace(tzinfo=UTC)
        if occurred_at.tzinfo is None
        else occurred_at.astimezone(UTC)
    )
    payload: dict[str, object] = {
        "sequence": sequence,
        "policy_decision_id": policy_decision_id,
        "event_type": event_type,
        "actor_id": actor_id,
        "action": action,
        "resource_id": resource_id,
        "matter_id": matter_id,
        "decision": decision,
        "reason_code": reason_code,
        "policy_version": policy_version,
        "correlation_id": correlation_id,
        "occurred_at": timestamp.isoformat(),
    }
    if source_id != LEGACY_SCOPE_MARKER:
        payload["source_id"] = source_id
        payload["requested_fields"] = requested_fields
    return payload


def _digest(previous_hash: str, payload: dict[str, object]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(f"{previous_hash}:{canonical}".encode()).hexdigest()


def append_authorization_event(
    session: Session,
    *,
    policy_decision_id: str,
    actor_id: str,
    action: str,
    resource_id: str,
    matter_id: str,
    decision: str,
    reason_code: str,
    policy_version: str,
    correlation_id: str,
    source_id: str,
    requested_fields: list[str],
) -> AuditEvent:
    """Append inside the caller's transaction so the decision and event commit together."""
    head = session.execute(
        select(AuditChainHead).where(AuditChainHead.id == 1).with_for_update()
    ).scalar_one()
    sequence = head.last_sequence + 1
    occurred_at = datetime.now(UTC)
    event_type = "authorization.allowed" if decision == "allow" else "authorization.denied"
    payload = _payload(
        sequence=sequence,
        policy_decision_id=policy_decision_id,
        event_type=event_type,
        actor_id=actor_id,
        action=action,
        resource_id=resource_id,
        matter_id=matter_id,
        source_id=source_id,
        requested_fields=requested_fields,
        decision=decision,
        reason_code=reason_code,
        policy_version=policy_version,
        correlation_id=correlation_id,
        occurred_at=occurred_at,
    )
    event_hash = _digest(head.last_hash, payload)
    event = AuditEvent(
        event_id=str(uuid4()),
        sequence=sequence,
        policy_decision_id=policy_decision_id,
        event_type=event_type,
        actor_id=actor_id,
        action=action,
        resource_id=resource_id,
        matter_id=matter_id,
        source_id=source_id,
        requested_fields=requested_fields,
        decision=decision,
        reason_code=reason_code,
        policy_version=policy_version,
        correlation_id=correlation_id,
        occurred_at=occurred_at,
        previous_hash=head.last_hash,
        event_hash=event_hash,
    )
    session.add(event)
    head.last_sequence = sequence
    head.last_hash = event_hash
    session.flush()
    return event


def verify_audit_chain(session: Session) -> bool:
    """Check sequence, prior-hash links, payload hashes, and the stored chain head."""
    head = session.get(AuditChainHead, 1)
    if head is None:
        return False
    previous_hash = GENESIS_HASH
    expected_sequence = 1
    events = session.scalars(select(AuditEvent).order_by(AuditEvent.sequence)).all()
    for event in events:
        if event.sequence != expected_sequence or event.previous_hash != previous_hash:
            return False
        payload = _payload(
            sequence=event.sequence,
            policy_decision_id=event.policy_decision_id,
            event_type=event.event_type,
            actor_id=event.actor_id,
            action=event.action,
            resource_id=event.resource_id,
            matter_id=event.matter_id,
            source_id=event.source_id,
            requested_fields=event.requested_fields,
            decision=event.decision,
            reason_code=event.reason_code,
            policy_version=event.policy_version,
            correlation_id=event.correlation_id,
            occurred_at=event.occurred_at,
        )
        calculated = _digest(previous_hash, payload)
        if calculated != event.event_hash:
            return False
        previous_hash = event.event_hash
        expected_sequence += 1
    return head.last_sequence == expected_sequence - 1 and head.last_hash == previous_hash
