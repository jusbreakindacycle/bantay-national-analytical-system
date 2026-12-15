from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from bantay.authorization import service
from bantay.authorization.service import AuditPersistenceError
from bantay.config import Settings
from bantay.models import AuditEvent, PolicyDecision
from bantay.synthetic.seed import LEGAL_BASIS, PURPOSE


def test_environment_defaults_to_disabled(monkeypatch) -> None:
    monkeypatch.delenv("BANTAY_ENV", raising=False)
    assert Settings.from_environment().synthetic_mode is False
    assert Settings.from_environment().environment == "disabled"


def test_audit_failure_rolls_back_decision_and_prevents_access(
    monkeypatch, session_factory
) -> None:
    def fail_audit(*args, **kwargs):
        raise SQLAlchemyError("synthetic test audit outage")

    monkeypatch.setattr(service, "append_authorization_event", fail_audit)
    with session_factory() as session:
        with pytest.raises(AuditPersistenceError):
            service.authorize_and_record(
                session,
                environment="synthetic",
                actor_id="synthetic-analyst-001",
                matter_id="SYN-MATTER-001",
                resource_id="SYN-RECORD-001",
                source_id="SYN-SOURCE-001",
                requested_fields=("title", "content"),
                purpose_code=PURPOSE,
                legal_basis_reference=LEGAL_BASIS,
                correlation_id="test-correlation",
            )
        assert session.scalar(select(PolicyDecision)) is None
        assert session.scalar(select(AuditEvent)) is None


def test_api_returns_service_unavailable_when_audit_cannot_persist(client, monkeypatch) -> None:
    from bantay.api import main as api_main

    def fail_audit(*args, **kwargs):
        raise AuditPersistenceError("synthetic test audit outage")

    monkeypatch.setattr(api_main, "authorize_and_record", fail_audit)
    response = client.post(
        "/api/v1/synthetic/records/access",
        headers={"X-Synthetic-Actor": "synthetic-analyst-001"},
        json={
            "matter_id": "SYN-MATTER-001",
            "record_id": "SYN-RECORD-001",
            "source_id": "SYN-SOURCE-001",
            "requested_fields": ["title", "content"],
            "purpose_code": PURPOSE,
            "legal_basis_reference": LEGAL_BASIS,
        },
    )
    assert response.status_code == 503
    assert "content" not in response.text
    assert "FICTIONAL TEST MATERIAL ONLY" not in response.text


def test_synthetic_access_route_is_disabled_outside_synthetic_mode(session_factory) -> None:
    from fastapi.testclient import TestClient

    from bantay.api.main import create_app
    from bantay.config import Settings

    app = create_app(
        settings=Settings(environment="development", database_url="sqlite+pysqlite:///:memory:"),
        session_factory=session_factory,
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/synthetic/records/access",
            headers={"X-Synthetic-Actor": "synthetic-analyst-001"},
            json={
                "matter_id": "SYN-MATTER-001",
                "record_id": "SYN-RECORD-001",
                "source_id": "SYN-SOURCE-001",
                "requested_fields": ["title", "content"],
                "purpose_code": PURPOSE,
                "legal_basis_reference": LEGAL_BASIS,
            },
        )
    assert response.status_code == 503
