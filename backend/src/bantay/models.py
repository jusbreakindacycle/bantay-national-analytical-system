"""Synthetic-only relational models for the first authorization slice."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class SyntheticActor(Base):
    __tablename__ = "synthetic_actors"
    __table_args__ = (CheckConstraint("is_synthetic = true", name="ck_actor_synthetic_only"),)

    actor_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False)


class SyntheticSource(Base):
    __tablename__ = "synthetic_sources"
    __table_args__ = (
        CheckConstraint("is_synthetic = true", name="ck_source_synthetic_only"),
        CheckConstraint("classification = 'synthetic'", name="ck_source_classification_synthetic"),
        CheckConstraint("status IN ('enabled', 'disabled')", name="ck_source_status"),
    )

    source_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    owner_controller: Mapped[str] = mapped_column(String(160), nullable=False)
    classification: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    permitted_purposes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    available_fields: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False)


class SyntheticMatter(Base):
    __tablename__ = "synthetic_matters"
    __table_args__ = (CheckConstraint("is_synthetic = true", name="ck_matter_synthetic_only"),)

    matter_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    purpose_code: Mapped[str] = mapped_column(String(96), nullable=False)
    legal_basis_reference: Mapped[str] = mapped_column(String(96), nullable=False)
    authorized_actor_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    allowed_actions: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    allowed_resource_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    allowed_source_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    allowed_fields: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False)


class SyntheticRecord(Base):
    __tablename__ = "synthetic_records"
    __table_args__ = (CheckConstraint("is_synthetic = true", name="ck_record_synthetic_only"),)

    record_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    matter_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("synthetic_matters.matter_id"), nullable=False
    )
    source_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("synthetic_sources.source_id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False)


class PolicyDecision(Base):
    __tablename__ = "policy_decisions"

    decision_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(96), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(64), nullable=False)
    matter_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_fields: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    purpose_code: Mapped[str] = mapped_column(String(96), nullable=False)
    legal_basis_reference: Mapped[str] = mapped_column(String(96), nullable=False)
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(24), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AuditChainHead(Base):
    __tablename__ = "audit_chain_head"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    last_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (UniqueConstraint("sequence", name="uq_audit_event_sequence"),)

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    policy_decision_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("policy_decisions.decision_id"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(96), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(64), nullable=False)
    matter_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_fields: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    decision: Mapped[str] = mapped_column(String(8), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(24), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    previous_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    event_hash: Mapped[str] = mapped_column(String(64), nullable=False)
