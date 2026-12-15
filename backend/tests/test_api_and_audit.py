from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from bantay.audit.ledger import verify_audit_chain
from bantay.authorization.service import authorize_and_record
from bantay.models import AuditEvent, PolicyDecision
from bantay.synthetic.seed import LEGAL_BASIS, PURPOSE

PAYLOAD = {
    "matter_id": "SYN-MATTER-001",
    "record_id": "SYN-RECORD-001",
    "source_id": "SYN-SOURCE-001",
    "requested_fields": ["title", "content"],
    "purpose_code": PURPOSE,
    "legal_basis_reference": LEGAL_BASIS,
}


def test_health_reports_database_ready(client) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "environment": "synthetic", "database": "ready"}


def test_authorized_synthetic_request_returns_record_and_is_audited(
    client, db_session: Session
) -> None:
    response = client.post(
        "/api/v1/synthetic/records/access",
        headers={"X-Synthetic-Actor": "synthetic-analyst-001"},
        json=PAYLOAD,
    )
    assert response.status_code == 200
    body = response.json()
    assert set(body["fields"]) == {"title", "content"}
    assert body["fields"]["title"] == "Synthetic procurement record A"
    assert "FICTIONAL TEST MATERIAL ONLY" in body["fields"]["content"]
    assert body["is_synthetic"] is True
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    event = db_session.scalar(select(AuditEvent).order_by(AuditEvent.sequence.desc()))
    assert decision is not None and decision.allowed is True
    assert decision.reason_code == "authorized"
    assert decision.source_id == "SYN-SOURCE-001"
    assert decision.requested_fields == ["title", "content"]
    assert event is not None and event.event_type == "authorization.allowed"
    assert event.decision == "allow"
    assert verify_audit_chain(db_session) is True


def test_missing_actor_is_denied_without_record_content(client, db_session: Session) -> None:
    response = client.post("/api/v1/synthetic/records/access", json=PAYLOAD)
    assert response.status_code == 403
    assert "content" not in response.text
    assert "FICTIONAL TEST MATERIAL ONLY" not in response.text
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    event = db_session.scalar(select(AuditEvent).order_by(AuditEvent.sequence.desc()))
    assert decision is not None and not decision.allowed
    assert decision.actor_id == "anonymous"
    assert decision.reason_code == "actor_unrecognized"
    assert event is not None and event.event_type == "authorization.denied"
    assert event.source_id == "SYN-SOURCE-001"
    assert event.requested_fields == ["title", "content"]
    assert event.decision == "deny"
    assert verify_audit_chain(db_session) is True


def _post(client, *, actor: str | None = "synthetic-analyst-001", payload=None):
    headers = {"X-Synthetic-Actor": actor} if actor is not None else {}
    return client.post("/api/v1/synthetic/records/access", headers=headers, json=payload or PAYLOAD)


def test_expired_matter_is_denied_and_audited(client, db_session: Session) -> None:
    response = _post(client, payload={**PAYLOAD, "matter_id": "SYN-MATTER-EXPIRED"})
    assert response.status_code == 403
    event = db_session.scalar(select(AuditEvent).order_by(AuditEvent.sequence.desc()))
    assert event is not None and event.reason_code == "matter_expired"


def test_unknown_actor_is_denied_and_audited(client, db_session: Session) -> None:
    response = _post(client, actor="synthetic-unknown-999")
    assert response.status_code == 403
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    assert decision is not None and decision.reason_code == "actor_unrecognized"


def test_viewer_role_is_denied_and_audited(client, db_session: Session) -> None:
    response = _post(client, actor="synthetic-viewer-001")
    assert response.status_code == 403
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    assert decision is not None and decision.reason_code == "role_not_permitted"


def test_actor_not_assigned_is_denied(client, db_session: Session) -> None:
    response = _post(client, actor="synthetic-analyst-002")
    assert response.status_code == 403
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    assert decision is not None and decision.reason_code == "actor_not_assigned"


def test_purpose_mismatch_is_denied(client, db_session: Session) -> None:
    response = _post(client, payload={**PAYLOAD, "purpose_code": "SYNTHETIC_OTHER_PURPOSE"})
    assert response.status_code == 403
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    assert decision is not None and decision.reason_code == "purpose_mismatch"


def test_legal_basis_mismatch_is_denied(client, db_session: Session) -> None:
    response = _post(client, payload={**PAYLOAD, "legal_basis_reference": "SYNTHETIC_OTHER_BASIS"})
    assert response.status_code == 403
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    assert decision is not None and decision.reason_code == "legal_basis_mismatch"


def test_resource_outside_approved_scope_is_denied(client, db_session: Session) -> None:
    response = _post(client, payload={**PAYLOAD, "record_id": "SYN-RECORD-002"})
    assert response.status_code == 403
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    assert decision is not None and decision.reason_code == "resource_out_of_scope"


def test_request_cannot_supply_actor_role_or_action(client) -> None:
    response = client.post(
        "/api/v1/synthetic/records/access",
        headers={"X-Synthetic-Actor": "synthetic-analyst-001"},
        json={
            **PAYLOAD,
            "actor_id": "synthetic-analyst-001",
            "role": "analyst",
            "action": "synthetic.record.read",
        },
    )
    assert response.status_code == 422


def test_audit_chain_detects_tampered_event(db_session: Session) -> None:
    _append_test_event(db_session)
    event = db_session.scalar(select(AuditEvent).order_by(AuditEvent.sequence.asc()))
    assert event is not None
    event.reason_code = "tampered_reason"
    db_session.flush()
    assert verify_audit_chain(db_session) is False


def test_audit_chain_detects_deleted_event(db_session: Session) -> None:
    _append_test_event(db_session)
    event = db_session.scalar(select(AuditEvent).order_by(AuditEvent.sequence.asc()))
    assert event is not None
    db_session.delete(event)
    db_session.flush()
    assert verify_audit_chain(db_session) is False


def _append_test_event(db_session: Session) -> None:
    authorize_and_record(
        db_session,
        environment="synthetic",
        actor_id="synthetic-analyst-001",
        matter_id="SYN-MATTER-001",
        resource_id="SYN-RECORD-001",
        source_id="SYN-SOURCE-001",
        requested_fields=("title", "content"),
        purpose_code=PURPOSE,
        legal_basis_reference=LEGAL_BASIS,
        correlation_id="audit-chain-test",
    )


def test_both_allowed_and_denied_decisions_are_recorded(client, db_session: Session) -> None:
    assert _post(client).status_code == 200
    assert _post(client, actor=None).status_code == 403
    assert db_session.scalar(select(func.count()).select_from(PolicyDecision)) == 2
    assert db_session.scalar(select(func.count()).select_from(AuditEvent)) == 2
    assert verify_audit_chain(db_session) is True



def test_unknown_source_is_denied_and_audited(client, db_session: Session) -> None:
    response = _post(client, payload={**PAYLOAD, "source_id": "SYN-SOURCE-MISSING"})
    assert response.status_code == 403
    assert "FICTIONAL TEST MATERIAL ONLY" not in response.text
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    event = db_session.scalar(select(AuditEvent).order_by(AuditEvent.sequence.desc()))
    assert decision is not None and decision.reason_code == "source_not_found"
    assert decision.source_id == "SYN-SOURCE-MISSING"
    assert decision.requested_fields == ["title", "content"]
    assert event is not None and event.source_id == "SYN-SOURCE-MISSING"
    assert verify_audit_chain(db_session) is True


def test_disabled_source_is_denied_and_audited(client, db_session: Session) -> None:
    response = _post(client, payload={**PAYLOAD, "source_id": "SYN-SOURCE-002"})
    assert response.status_code == 403
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    assert decision is not None and decision.reason_code == "source_disabled"
    assert verify_audit_chain(db_session) is True


def test_source_outside_matter_scope_is_denied_and_audited(client, db_session: Session) -> None:
    response = _post(client, payload={**PAYLOAD, "source_id": "SYN-SOURCE-003"})
    assert response.status_code == 403
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    assert decision is not None and decision.reason_code == "source_out_of_scope"
    assert verify_audit_chain(db_session) is True


def test_mixed_allowed_and_disallowed_fields_are_denied_as_a_whole(
    client, db_session: Session
) -> None:
    response = _post(
        client,
        payload={**PAYLOAD, "requested_fields": ["title", "administrative_notes"]},
    )
    assert response.status_code == 403
    assert "FICTIONAL TEST MATERIAL ONLY" not in response.text
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    event = db_session.scalar(select(AuditEvent).order_by(AuditEvent.sequence.desc()))
    assert decision is not None and decision.reason_code == "field_out_of_scope"
    assert decision.requested_fields == ["title", "administrative_notes"]
    assert event is not None and event.requested_fields == ["title", "administrative_notes"]
    assert verify_audit_chain(db_session) is True


def test_empty_requested_fields_are_denied_and_audited(client, db_session: Session) -> None:
    response = _post(client, payload={**PAYLOAD, "requested_fields": []})
    assert response.status_code == 403
    decision = db_session.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
    assert decision is not None and decision.reason_code == "fields_required"
    assert decision.requested_fields == []
    assert verify_audit_chain(db_session) is True


def test_audit_hash_covers_requested_fields(db_session: Session) -> None:
    _append_test_event(db_session)
    event = db_session.scalar(select(AuditEvent).order_by(AuditEvent.sequence.desc()))
    assert event is not None
    event.requested_fields = ["title"]
    db_session.flush()
    assert verify_audit_chain(db_session) is False
