"""SCRATCH-ONLY validation for the EI-02 FK-ordering candidate. Not for the repository."""

from __future__ import annotations

import os
import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bantay.api.main import create_app
from bantay.audit import ledger
from bantay.authorization import service
from bantay.authorization.service import AuditPersistenceError, authorize_and_record
from bantay.config import Settings
from bantay.database import build_engine, build_session_factory
from bantay.models import AuditEvent, PolicyDecision
from bantay.synthetic.seed import LEGAL_BASIS, PURPOSE

DATABASE_URL = os.getenv("DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL.startswith(("postgresql://", "postgresql+psycopg://")),
    reason="PostgreSQL only",
)
BODY = {
    "matter_id": "SYN-MATTER-001",
    "record_id": "SYN-RECORD-001",
    "purpose_code": PURPOSE,
    "legal_basis_reference": LEGAL_BASIS,
}
ACTOR = {"X-Synthetic-Actor": "synthetic-analyst-001"}


@pytest.fixture
def factory():
    engine = build_engine(DATABASE_URL)  # production configuration: autoflush=False
    yield build_session_factory(engine)
    engine.dispose()


@pytest.fixture
def client(factory):
    app = create_app(
        settings=Settings(environment="synthetic", database_url=DATABASE_URL),
        session_factory=factory,
    )
    with TestClient(app) as c:
        yield c


def counts(factory):
    with factory() as s:
        return (
            s.scalar(select(func.count()).select_from(PolicyDecision)),
            s.scalar(select(func.count()).select_from(AuditEvent)),
        )


def test_api_allowed_creates_exactly_one_decision_and_one_event(client, factory):
    before = counts(factory)
    r = client.post("/api/v1/synthetic/records/access", json=BODY, headers=ACTOR)
    assert r.status_code == 200, r.text
    after = counts(factory)
    assert (after[0] - before[0], after[1] - before[1]) == (1, 1)
    with factory() as s:
        latest = s.scalar(select(PolicyDecision).order_by(PolicyDecision.decided_at.desc()))
        assert latest.allowed is True
        events = s.scalars(
            select(AuditEvent).where(AuditEvent.policy_decision_id == latest.decision_id)
        ).all()
        assert len(events) == 1


def test_api_denied_records_one_decision_and_one_event_and_no_record_content(client, factory):
    before = counts(factory)
    r = client.post("/api/v1/synthetic/records/access", json=BODY)  # no actor header
    assert r.status_code == 403
    assert "SYN-RECORD-001" not in r.text
    assert "content" not in r.json()
    after = counts(factory)
    assert (after[0] - before[0], after[1] - before[1]) == (1, 1)


def test_audit_insert_failure_rolls_back_decision(client, factory, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("injected audit failure")

    monkeypatch.setattr(service, "append_authorization_event", boom)
    before = counts(factory)
    r = client.post("/api/v1/synthetic/records/access", json=BODY, headers=ACTOR)
    assert r.status_code == 503
    assert "SYN-RECORD-001" not in r.text
    assert counts(factory) == before


def test_audit_failure_after_flush_rolls_back_flushed_rows(factory, monkeypatch):
    real = ledger.append_authorization_event

    def insert_then_fail(session, **kwargs):
        real(session, **kwargs)  # event row is flushed into the transaction...
        raise RuntimeError("fail after flush")  # ...then the write fails

    monkeypatch.setattr(service, "append_authorization_event", insert_then_fail)
    before = counts(factory)
    with factory() as s:
        with pytest.raises(AuditPersistenceError):
            authorize_and_record(
                s,
                environment="synthetic",
                actor_id="synthetic-analyst-001",
                matter_id="SYN-MATTER-001",
                resource_id="SYN-RECORD-001",
                purpose_code=PURPOSE,
                legal_basis_reference=LEGAL_BASIS,
                correlation_id="rollback-after-flush",
            )
    assert counts(factory) == before


def test_foreign_key_still_enforced_on_postgresql(factory):
    # Self-contained: builds the row from explicit values, so it does not depend on prior events.
    from datetime import UTC, datetime
    with factory() as s:
        s.add(
            AuditEvent(
                event_id=str(uuid.uuid4()),
                sequence=10_000_000,
                policy_decision_id=str(uuid.uuid4()),  # references no existing decision
                event_type="authorization",
                actor_id="synthetic-analyst-001",
                action="synthetic.record.read",
                resource_id="SYN-RECORD-001",
                matter_id="SYN-MATTER-001",
                decision="allow",
                reason_code="fk-test",
                policy_version="v1",
                correlation_id="fk-test",
                occurred_at=datetime.now(UTC),
                previous_hash="0" * 64,
                event_hash="0" * 64,
            )
        )
        with pytest.raises(IntegrityError):
            s.flush()
        s.rollback()


def test_repeated_api_calls_produce_no_duplicate_events(client, factory):
    before = counts(factory)
    for _ in range(5):
        assert client.post("/api/v1/synthetic/records/access", json=BODY, headers=ACTOR).status_code == 200
    after = counts(factory)
    assert (after[0] - before[0], after[1] - before[1]) == (5, 5)
    with factory() as s:
        rows = s.execute(
            select(AuditEvent.policy_decision_id, func.count())
            .group_by(AuditEvent.policy_decision_id)
            .having(func.count() > 1)
        ).all()
        assert rows == []


def test_chain_verifies_after_api_and_concurrent_writes(factory):
    errors: list[BaseException] = []
    results: list[bool] = []

    def worker():
        try:
            for _ in range(10):
                with factory() as s:
                    authorize_and_record(
                        s,
                        environment="synthetic",
                        actor_id="synthetic-analyst-001",
                        matter_id="SYN-MATTER-001",
                        resource_id="SYN-RECORD-001",
                        purpose_code=PURPOSE,
                        legal_basis_reference=LEGAL_BASIS,
                        correlation_id="concurrency",
                    )
        except BaseException as exc:  # noqa: BLE001 - record every failure
            errors.append(exc)

    before = counts(factory)
    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    after = counts(factory)
    assert errors == []
    assert (after[0] - before[0], after[1] - before[1]) == (40, 40)
    with factory() as s:
        seqs = s.scalars(select(AuditEvent.sequence).order_by(AuditEvent.sequence)).all()
        assert seqs == list(range(1, len(seqs) + 1)), "sequence has gaps or duplicates"
        assert ledger.verify_audit_chain(s) is True
