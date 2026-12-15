from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from bantay.models import (
    AuditEvent,
    PolicyDecision,
    SyntheticActor,
    SyntheticMatter,
    SyntheticRecord,
    SyntheticSource,
)
from bantay.synthetic.seed import seed_synthetic_session


def test_synthetic_seed_is_idempotent(session_factory) -> None:
    with session_factory.begin() as session:
        seed_synthetic_session(session)
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SyntheticActor)) == 4
        assert session.scalar(select(func.count()).select_from(SyntheticSource)) == 3
        assert session.scalar(select(func.count()).select_from(SyntheticMatter)) == 2
        assert session.scalar(select(func.count()).select_from(SyntheticRecord)) == 2
        assert all(row.is_synthetic for row in session.scalars(select(SyntheticActor)).all())
        assert all(row.is_synthetic for row in session.scalars(select(SyntheticMatter)).all())
        assert all(row.is_synthetic for row in session.scalars(select(SyntheticRecord)).all())


def test_alembic_migration_applies_to_clean_sqlite_database(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    database_path = tmp_path / "migration-test.sqlite"
    config = Config("alembic.ini")
    config.set_main_option("script_location", "migrations")
    config.set_main_option("sqlalchemy.url", f"sqlite+pysqlite:///{database_path}")
    command.upgrade(config, "head")
    engine = create_engine(f"sqlite+pysqlite:///{database_path}")
    try:
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(SyntheticActor)) == 0
            decision_id = str(uuid4())
            correlation_id = str(uuid4())
            session.add(
                PolicyDecision(
                    decision_id=decision_id,
                    actor_id="synthetic-test-actor",
                    actor_role="analyst",
                    action="synthetic.record.read",
                    resource_id="SYN-RECORD-001",
                    matter_id="SYN-MATTER-001",
                    source_id="SYN-SOURCE-001",
                    requested_fields=["title"],
                    purpose_code="SYNTHETIC_TEST_PURPOSE",
                    legal_basis_reference="SYNTHETIC_TEST_REFERENCE",
                    allowed=True,
                    reason_code="authorized",
                    policy_version="1.0.0",
                    correlation_id=correlation_id,
                    decided_at=datetime.now(UTC),
                )
            )
            session.add(
                AuditEvent(
                    event_id=str(uuid4()),
                    sequence=1,
                    policy_decision_id=decision_id,
                    event_type="authorization.allowed",
                    actor_id="synthetic-test-actor",
                    action="synthetic.record.read",
                    resource_id="SYN-RECORD-001",
                    matter_id="SYN-MATTER-001",
                    source_id="SYN-SOURCE-001",
                    requested_fields=["title"],
                    decision="allow",
                    reason_code="authorized",
                    policy_version="1.0.0",
                    correlation_id=correlation_id,
                    occurred_at=datetime.now(UTC),
                    previous_hash="0" * 64,
                    event_hash="1" * 64,
                )
            )
            session.commit()
            for table in (PolicyDecision, AuditEvent):
                with pytest.raises(SQLAlchemyError):
                    session.execute(update(table).values(reason_code="tampered"))
                    session.commit()
                session.rollback()
            assert session.get(PolicyDecision, decision_id) is not None
    finally:
        engine.dispose()


def test_synthetic_seed_refuses_non_synthetic_environment(monkeypatch) -> None:
    from bantay.synthetic.seed import seed_synthetic_data

    monkeypatch.setenv("BANTAY_ENV", "development")
    with pytest.raises(RuntimeError, match="disabled outside BANTAY_ENV=synthetic"):
        seed_synthetic_data("sqlite+pysqlite:///:memory:")
