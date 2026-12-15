"""Create synthetic-only authorization, decision and audit tables.

Revision ID: 0001_synthetic_auth
Revises:
"""

from __future__ import annotations

import hashlib

import sqlalchemy as sa

from alembic import op

revision = "0001_synthetic_auth"
down_revision = None
branch_labels = None
depends_on = None

GENESIS_HASH = hashlib.sha256(b"BANTAY_SYNTHETIC_AUDIT_CHAIN_V1").hexdigest()


def upgrade() -> None:
    op.create_table(
        "synthetic_actors",
        sa.Column("actor_id", sa.String(length=64), primary_key=True),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.CheckConstraint("is_synthetic = true", name="ck_actor_synthetic_only"),
    )
    op.create_table(
        "synthetic_matters",
        sa.Column("matter_id", sa.String(length=64), primary_key=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("purpose_code", sa.String(length=96), nullable=False),
        sa.Column("legal_basis_reference", sa.String(length=96), nullable=False),
        sa.Column("authorized_actor_ids", sa.JSON(), nullable=False),
        sa.Column("allowed_actions", sa.JSON(), nullable=False),
        sa.Column("allowed_resource_ids", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.CheckConstraint("is_synthetic = true", name="ck_matter_synthetic_only"),
    )
    op.create_table(
        "synthetic_records",
        sa.Column("record_id", sa.String(length=64), primary_key=True),
        sa.Column(
            "matter_id",
            sa.String(length=64),
            sa.ForeignKey("synthetic_matters.matter_id"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.CheckConstraint("is_synthetic = true", name="ck_record_synthetic_only"),
    )
    op.create_table(
        "policy_decisions",
        sa.Column("decision_id", sa.String(length=36), primary_key=True),
        sa.Column("actor_id", sa.String(length=64), nullable=False),
        sa.Column("actor_role", sa.String(length=32), nullable=True),
        sa.Column("action", sa.String(length=96), nullable=False),
        sa.Column("resource_id", sa.String(length=64), nullable=False),
        sa.Column("matter_id", sa.String(length=64), nullable=False),
        sa.Column("purpose_code", sa.String(length=96), nullable=False),
        sa.Column("legal_basis_reference", sa.String(length=96), nullable=False),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("policy_version", sa.String(length=24), nullable=False),
        sa.Column("correlation_id", sa.String(length=36), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "audit_chain_head",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("last_sequence", sa.Integer(), nullable=False),
        sa.Column("last_hash", sa.String(length=64), nullable=False),
    )
    op.bulk_insert(
        sa.table(
            "audit_chain_head",
            sa.column("id", sa.Integer()),
            sa.column("last_sequence", sa.Integer()),
            sa.column("last_hash", sa.String(length=64)),
        ),
        [{"id": 1, "last_sequence": 0, "last_hash": GENESIS_HASH}],
    )
    op.create_table(
        "audit_events",
        sa.Column("event_id", sa.String(length=36), primary_key=True),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column(
            "policy_decision_id",
            sa.String(length=36),
            sa.ForeignKey("policy_decisions.decision_id"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=96), nullable=False),
        sa.Column("resource_id", sa.String(length=64), nullable=False),
        sa.Column("matter_id", sa.String(length=64), nullable=False),
        sa.Column("decision", sa.String(length=8), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("policy_version", sa.String(length=24), nullable=False),
        sa.Column("correlation_id", sa.String(length=36), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("previous_hash", sa.String(length=64), nullable=False),
        sa.Column("event_hash", sa.String(length=64), nullable=False),
        sa.UniqueConstraint("sequence", name="uq_audit_event_sequence"),
    )

    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.execute("""
            CREATE OR REPLACE FUNCTION bantay_reject_immutable_change()
            RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'BANTAY decision and audit records are append-only';
            END;
            $$;
        """)
        op.execute(
            "CREATE TRIGGER policy_decisions_append_only "
            "BEFORE UPDATE OR DELETE ON policy_decisions "
            "FOR EACH ROW EXECUTE FUNCTION bantay_reject_immutable_change();"
        )
        op.execute(
            "CREATE TRIGGER audit_events_append_only "
            "BEFORE UPDATE OR DELETE ON audit_events "
            "FOR EACH ROW EXECUTE FUNCTION bantay_reject_immutable_change();"
        )
    elif dialect == "sqlite":
        for table, prefix in (
            ("policy_decisions", "policy_decisions"),
            ("audit_events", "audit_events"),
        ):
            for operation in ("UPDATE", "DELETE"):
                name = f"{prefix}_no_{operation.lower()}"
                op.execute(
                    f"CREATE TRIGGER {name} BEFORE {operation} ON {table} "
                    "BEGIN SELECT RAISE(ABORT, "
                    "'BANTAY decision and audit records are append-only'); END;"
                )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS policy_decisions_append_only ON policy_decisions;")
        op.execute("DROP TRIGGER IF EXISTS audit_events_append_only ON audit_events;")
        op.execute("DROP FUNCTION IF EXISTS bantay_reject_immutable_change();")
    elif dialect == "sqlite":
        for name in (
            "policy_decisions_no_update",
            "policy_decisions_no_delete",
            "audit_events_no_update",
            "audit_events_no_delete",
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {name};")
    op.drop_table("audit_events")
    op.drop_table("audit_chain_head")
    op.drop_table("policy_decisions")
    op.drop_table("synthetic_records")
    op.drop_table("synthetic_matters")
    op.drop_table("synthetic_actors")
