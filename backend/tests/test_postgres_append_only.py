from __future__ import annotations

import os

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from bantay.authorization.service import authorize_and_record
from bantay.database import build_engine
from bantay.models import AuditEvent, PolicyDecision
from bantay.synthetic.seed import LEGAL_BASIS, PURPOSE

DATABASE_URL = os.getenv("DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL.startswith(("postgresql://", "postgresql+psycopg://")),
    reason="PostgreSQL append-only trigger checks run in the CI PostgreSQL service.",
)


def test_postgresql_rejects_mutation_and_deletion_of_decisions_and_audit_events() -> None:
    engine = build_engine(DATABASE_URL)
    try:
        with Session(engine) as session:
            authorize_and_record(
                session,
                environment="synthetic",
                actor_id="synthetic-analyst-001",
                matter_id="SYN-MATTER-001",
                resource_id="SYN-RECORD-001",
                source_id="SYN-SOURCE-001",
                requested_fields=("title", "content"),
                purpose_code=PURPOSE,
                legal_basis_reference=LEGAL_BASIS,
                correlation_id="postgres-append-only-test",
            )
            decision = session.scalar(
                select(PolicyDecision).order_by(PolicyDecision.decided_at.desc())
            )
            event = session.scalar(select(AuditEvent).order_by(AuditEvent.sequence.desc()))
            assert decision is not None and event is not None
            decision_id, event_id = decision.decision_id, event.event_id

        for statement in (
            update(PolicyDecision)
            .where(PolicyDecision.decision_id == decision_id)
            .values(reason_code="tampered"),
            delete(PolicyDecision).where(PolicyDecision.decision_id == decision_id),
            update(AuditEvent)
            .where(AuditEvent.event_id == event_id)
            .values(reason_code="tampered"),
            delete(AuditEvent).where(AuditEvent.event_id == event_id),
        ):
            with Session(engine) as session:
                with pytest.raises(SQLAlchemyError):
                    session.execute(statement)
                    session.commit()
                session.rollback()

        with Session(engine) as session:
            assert session.get(PolicyDecision, decision_id) is not None
            assert session.get(AuditEvent, event_id) is not None
    finally:
        engine.dispose()
