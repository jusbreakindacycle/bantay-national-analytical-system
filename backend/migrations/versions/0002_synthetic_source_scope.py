"""Add synthetic source registry and field-scoped authorization.

Revision ID: 0002_source_scope
Revises: 0001_synthetic_auth
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_source_scope"
down_revision = "0001_synthetic_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "synthetic_sources",
        sa.Column("source_id", sa.String(length=64), primary_key=True),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column("owner_controller", sa.String(length=160), nullable=False),
        sa.Column("classification", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("permitted_purposes", sa.JSON(), nullable=False),
        sa.Column("available_fields", sa.JSON(), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.CheckConstraint("is_synthetic = true", name="ck_source_synthetic_only"),
        sa.CheckConstraint(
            "classification = 'synthetic'",
            name="ck_source_classification_synthetic",
        ),
        sa.CheckConstraint("status IN ('enabled', 'disabled')", name="ck_source_status"),
    )
    source_table = sa.table(
        "synthetic_sources",
        sa.column("source_id", sa.String()),
        sa.column("display_name", sa.String()),
        sa.column("owner_controller", sa.String()),
        sa.column("classification", sa.String()),
        sa.column("status", sa.String()),
        sa.column("permitted_purposes", sa.JSON()),
        sa.column("available_fields", sa.JSON()),
        sa.column("is_synthetic", sa.Boolean()),
    )
    op.bulk_insert(
        source_table,
        [
            {
                "source_id": "SYN-SOURCE-001",
                "display_name": "Synthetic procurement record registry",
                "owner_controller": "Synthetic fixture owner",
                "classification": "synthetic",
                "status": "enabled",
                "permitted_purposes": ["SYNTHETIC_PROCUREMENT_INTEGRITY_REVIEW"],
                "available_fields": ["record_id", "title", "content"],
                "is_synthetic": True,
            },
            {
                "source_id": "SYN-SOURCE-002",
                "display_name": "Synthetic disabled source",
                "owner_controller": "Synthetic fixture owner",
                "classification": "synthetic",
                "status": "disabled",
                "permitted_purposes": ["SYNTHETIC_PROCUREMENT_INTEGRITY_REVIEW"],
                "available_fields": ["record_id", "title", "content"],
                "is_synthetic": True,
            },
            {
                "source_id": "SYN-SOURCE-003",
                "display_name": "Synthetic purpose-restricted source",
                "owner_controller": "Synthetic fixture owner",
                "classification": "synthetic",
                "status": "enabled",
                "permitted_purposes": ["SYNTHETIC_OTHER_PURPOSE"],
                "available_fields": ["record_id", "title", "content"],
                "is_synthetic": True,
            },
        ],
    )
    op.add_column(
        "synthetic_matters",
        sa.Column("allowed_source_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "synthetic_matters",
        sa.Column("allowed_fields", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    update_scope = sa.text(
        "UPDATE synthetic_matters "
        "SET allowed_source_ids=:source_ids, allowed_fields=:allowed_fields"
    ).bindparams(
        sa.bindparam("source_ids", type_=sa.JSON()),
        sa.bindparam("allowed_fields", type_=sa.JSON()),
    )
    op.get_bind().execute(
        update_scope,
        {
            "source_ids": ["SYN-SOURCE-001"],
            "allowed_fields": ["record_id", "title", "content"],
        },
    )
    with op.batch_alter_table("synthetic_records") as batch:
        batch.add_column(sa.Column("source_id", sa.String(length=64), nullable=True))
        batch.create_foreign_key(
            "fk_synthetic_records_source_id",
            "synthetic_sources",
            ["source_id"],
            ["source_id"],
        )
    op.execute("UPDATE synthetic_records SET source_id='SYN-SOURCE-001'")
    with op.batch_alter_table("synthetic_records") as batch:
        batch.alter_column("source_id", existing_type=sa.String(length=64), nullable=False)

    for table_name in ("policy_decisions", "audit_events"):
        op.add_column(
            table_name,
            sa.Column(
                "source_id",
                sa.String(length=64),
                nullable=False,
                server_default=sa.text("'SYNTHETIC_LEGACY_UNSCOPED'"),
            ),
        )
        op.add_column(
            table_name,
            sa.Column(
                "requested_fields",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            ),
        )


def downgrade() -> None:
    for table_name in ("audit_events", "policy_decisions"):
        with op.batch_alter_table(table_name) as batch:
            batch.drop_column("requested_fields")
            batch.drop_column("source_id")
    with op.batch_alter_table("synthetic_records") as batch:
        batch.drop_constraint("fk_synthetic_records_source_id", type_="foreignkey")
        batch.drop_column("source_id")
    with op.batch_alter_table("synthetic_matters") as batch:
        batch.drop_column("allowed_fields")
        batch.drop_column("allowed_source_ids")
    op.drop_table("synthetic_sources")
