"""Idempotent seed of fictional records, identities and policy fixtures."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from bantay.audit.ledger import GENESIS_HASH
from bantay.config import Settings
from bantay.database import build_engine, build_session_factory
from bantay.models import (
    AuditChainHead,
    SyntheticActor,
    SyntheticMatter,
    SyntheticRecord,
    SyntheticSource,
)

PURPOSE = "SYNTHETIC_PROCUREMENT_INTEGRITY_REVIEW"
LEGAL_BASIS = "SYNTHETIC_AUTHORITY_REFERENCE_ONLY"
EXPIRY = datetime(2030, 1, 1, tzinfo=UTC)


def seed_synthetic_session(session: Session) -> None:
    """Insert or update deterministic synthetic fixtures in an existing session."""
    if session.get(AuditChainHead, 1) is None:
        session.add(AuditChainHead(id=1, last_sequence=0, last_hash=GENESIS_HASH))
    sources = [
        SyntheticSource(
            source_id="SYN-SOURCE-001",
            display_name="Synthetic procurement record registry",
            owner_controller="Synthetic fixture owner",
            classification="synthetic",
            status="enabled",
            permitted_purposes=[PURPOSE],
            available_fields=["record_id", "title", "content"],
            is_synthetic=True,
        ),
        SyntheticSource(
            source_id="SYN-SOURCE-002",
            display_name="Synthetic disabled source",
            owner_controller="Synthetic fixture owner",
            classification="synthetic",
            status="disabled",
            permitted_purposes=[PURPOSE],
            available_fields=["record_id", "title", "content"],
            is_synthetic=True,
        ),
        SyntheticSource(
            source_id="SYN-SOURCE-003",
            display_name="Synthetic purpose-restricted source",
            owner_controller="Synthetic fixture owner",
            classification="synthetic",
            status="enabled",
            permitted_purposes=["SYNTHETIC_OTHER_PURPOSE"],
            available_fields=["record_id", "title", "content"],
            is_synthetic=True,
        ),
    ]
    for source in sources:
        session.merge(source)
    actors = [
        SyntheticActor(
            actor_id="synthetic-analyst-001", role="analyst", is_active=True, is_synthetic=True
        ),
        SyntheticActor(
            actor_id="synthetic-viewer-001", role="viewer", is_active=True, is_synthetic=True
        ),
        SyntheticActor(
            actor_id="synthetic-analyst-002", role="analyst", is_active=True, is_synthetic=True
        ),
        SyntheticActor(
            actor_id="synthetic-disabled-001", role="analyst", is_active=False, is_synthetic=True
        ),
    ]
    for actor in actors:
        session.merge(actor)
    matters = [
        SyntheticMatter(
            matter_id="SYN-MATTER-001",
            status="approved",
            purpose_code=PURPOSE,
            legal_basis_reference=LEGAL_BASIS,
            authorized_actor_ids=["synthetic-analyst-001"],
            allowed_actions=["synthetic.record.read"],
            allowed_resource_ids=["SYN-RECORD-001"],
            allowed_source_ids=["SYN-SOURCE-001"],
            allowed_fields=["record_id", "title", "content"],
            expires_at=EXPIRY,
            is_synthetic=True,
        ),
        SyntheticMatter(
            matter_id="SYN-MATTER-EXPIRED",
            status="approved",
            purpose_code=PURPOSE,
            legal_basis_reference=LEGAL_BASIS,
            authorized_actor_ids=["synthetic-analyst-001"],
            allowed_actions=["synthetic.record.read"],
            allowed_resource_ids=["SYN-RECORD-001"],
            allowed_source_ids=["SYN-SOURCE-001"],
            allowed_fields=["record_id", "title", "content"],
            expires_at=datetime(2020, 1, 1, tzinfo=UTC),
            is_synthetic=True,
        ),
    ]
    for matter in matters:
        session.merge(matter)
    records = [
        SyntheticRecord(
            record_id="SYN-RECORD-001",
            matter_id="SYN-MATTER-001",
            source_id="SYN-SOURCE-001",
            title="Synthetic procurement record A",
            content=(
                "FICTIONAL TEST MATERIAL ONLY. No real person, organization, "
                "transaction or government information."
            ),
            is_synthetic=True,
        ),
        SyntheticRecord(
            record_id="SYN-RECORD-002",
            matter_id="SYN-MATTER-001",
            source_id="SYN-SOURCE-001",
            title="Synthetic procurement record B (out of scope)",
            content="FICTIONAL TEST MATERIAL ONLY. This record is outside the seeded scope.",
            is_synthetic=True,
        ),
    ]
    for record in records:
        session.merge(record)


def seed_synthetic_data(database_url: str | None = None) -> None:
    settings = Settings.from_environment()
    if not settings.synthetic_mode:
        raise RuntimeError("Synthetic seed is disabled outside BANTAY_ENV=synthetic.")
    engine = build_engine(database_url or settings.database_url)
    factory = build_session_factory(engine)
    try:
        with factory.begin() as session:
            seed_synthetic_session(session)
    finally:
        engine.dispose()


if __name__ == "__main__":
    seed_synthetic_data()
    logging.getLogger(__name__).info("Synthetic BANTAY fixtures seeded idempotently.")
