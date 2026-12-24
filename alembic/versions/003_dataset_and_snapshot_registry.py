"""Dataset and snapshot registry schema with immutability triggers.

Revision ID: 003_dataset
Revises: 002_triggers
Create Date: 2026-11-10 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "003_dataset"
down_revision: Union[str, None] = "002_triggers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# -----------------------------------------------------------------------------
# SQLite Triggers
# -----------------------------------------------------------------------------
SQLITE_SNAPSHOT_UPDATE = """
CREATE TRIGGER IF NOT EXISTS trg_prevent_suite_snapshot_update
BEFORE UPDATE ON suite_snapshots
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Suite snapshots are permanently immutable and cannot be updated.');
END;
"""

SQLITE_SNAPSHOT_DELETE = """
CREATE TRIGGER IF NOT EXISTS trg_prevent_suite_snapshot_delete
BEFORE DELETE ON suite_snapshots
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Suite snapshots are permanently immutable and cannot be deleted.');
END;
"""

SQLITE_SUITE_DELETE_WITH_SNAPSHOTS = """
CREATE TRIGGER IF NOT EXISTS trg_prevent_test_suite_delete_with_snapshots
BEFORE DELETE ON test_suites
FOR EACH ROW
WHEN (EXISTS (SELECT 1 FROM suite_snapshots WHERE suite_id = OLD.id))
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot delete test suite containing immutable snapshots.');
END;
"""

SQLITE_TRIGGERS_UPGRADE = [
    SQLITE_SNAPSHOT_UPDATE,
    SQLITE_SNAPSHOT_DELETE,
    SQLITE_SUITE_DELETE_WITH_SNAPSHOTS,
]

SQLITE_TRIGGERS_DOWNGRADE = [
    "DROP TRIGGER IF EXISTS trg_prevent_suite_snapshot_update;",
    "DROP TRIGGER IF EXISTS trg_prevent_suite_snapshot_delete;",
    "DROP TRIGGER IF EXISTS trg_prevent_test_suite_delete_with_snapshots;",
]

# -----------------------------------------------------------------------------
# PostgreSQL Triggers
# -----------------------------------------------------------------------------
PG_FN_SNAPSHOT_MUTATION = """
CREATE OR REPLACE FUNCTION fn_prevent_suite_snapshot_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Suite snapshots are permanently immutable and cannot be updated.';
END;
$$ LANGUAGE plpgsql;
"""

PG_TRG_SNAPSHOT_UPDATE = """
CREATE TRIGGER trg_suite_snapshots_immutable_update
BEFORE UPDATE ON suite_snapshots
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_suite_snapshot_mutation();
"""

PG_FN_SNAPSHOT_DELETION = """
CREATE OR REPLACE FUNCTION fn_prevent_suite_snapshot_deletion()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Suite snapshots are permanently immutable and cannot be deleted.';
END;
$$ LANGUAGE plpgsql;
"""

PG_TRG_SNAPSHOT_DELETE = """
CREATE TRIGGER trg_suite_snapshots_immutable_delete
BEFORE DELETE ON suite_snapshots
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_suite_snapshot_deletion();
"""

PG_FN_SUITE_DELETION = """
CREATE OR REPLACE FUNCTION fn_prevent_test_suite_deletion_with_snapshots()
RETURNS TRIGGER AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM suite_snapshots
        WHERE suite_id = OLD.id
    ) THEN
        RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Cannot delete test suite (%) containing immutable snapshots.', OLD.id;
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;
"""

PG_TRG_SUITE_DELETE = """
CREATE TRIGGER trg_test_suites_immutable_delete
BEFORE DELETE ON test_suites
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_test_suite_deletion_with_snapshots();
"""

PG_TRIGGERS_UPGRADE = [
    PG_FN_SNAPSHOT_MUTATION,
    PG_TRG_SNAPSHOT_UPDATE,
    PG_FN_SNAPSHOT_DELETION,
    PG_TRG_SNAPSHOT_DELETE,
    PG_FN_SUITE_DELETION,
    PG_TRG_SUITE_DELETE,
]

PG_TRIGGERS_DOWNGRADE = [
    "DROP TRIGGER IF EXISTS trg_test_suites_immutable_delete ON test_suites;",
    "DROP FUNCTION IF EXISTS fn_prevent_test_suite_deletion_with_snapshots();",
    "DROP TRIGGER IF EXISTS trg_suite_snapshots_immutable_delete ON suite_snapshots;",
    "DROP FUNCTION IF EXISTS fn_prevent_suite_snapshot_deletion();",
    "DROP TRIGGER IF EXISTS trg_suite_snapshots_immutable_update ON suite_snapshots;",
    "DROP FUNCTION IF EXISTS fn_prevent_suite_snapshot_mutation();",
]


def upgrade() -> None:
    # 1. test_cases
    op.create_table(
        "test_cases",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("input_variables", sa.JSON(), nullable=False),
        sa.Column("expected_outcomes", sa.JSON(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_test_cases_name", "test_cases", ["name"])
    op.create_index("idx_test_cases_category", "test_cases", ["category"])

    # 2. test_suites
    op.create_table(
        "test_suites",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("prompt_family_id", sa.String(length=36), nullable=True),
        sa.Column("prompt_version_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["prompt_family_id"], ["prompt_families.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["prompt_version_id"], ["prompt_versions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_test_suites_name", "test_suites", ["name"])
    op.create_index("idx_test_suites_prompt_family", "test_suites", ["prompt_family_id"])
    op.create_index("idx_test_suites_prompt_version", "test_suites", ["prompt_version_id"])

    # 3. test_suite_cases
    op.create_table(
        "test_suite_cases",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("suite_id", sa.String(length=36), nullable=False),
        sa.Column("case_id", sa.String(length=36), nullable=False),
        sa.Column("order_index", sa.Integer(), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["case_id"], ["test_cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["suite_id"], ["test_suites.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("suite_id", "case_id", name="uq_suite_case"),
    )
    op.create_index("idx_suite_case_order", "test_suite_cases", ["suite_id", "order_index"])

    # 4. suite_snapshots
    op.create_table(
        "suite_snapshots",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("suite_id", sa.String(length=36), nullable=False),
        sa.Column("snapshot_version", sa.Integer(), nullable=False),
        sa.Column("snapshot_fingerprint", sa.String(length=80), nullable=False),
        sa.Column("snapshot_content", sa.JSON(), nullable=False),
        sa.Column("case_count", sa.Integer(), nullable=False),
        sa.Column("provenance_metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["suite_id"], ["test_suites.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("suite_id", "snapshot_version", name="uq_suite_snapshot_version"),
    )
    op.create_index("idx_snapshot_fingerprint", "suite_snapshots", ["snapshot_fingerprint"])

    # 5. Install Triggers
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "sqlite":
        for stmt in SQLITE_TRIGGERS_UPGRADE:
            op.execute(sa.text(stmt.strip()))
    elif dialect == "postgresql":
        for stmt in PG_TRIGGERS_UPGRADE:
            op.execute(sa.text(stmt.strip()))


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "sqlite":
        for stmt in SQLITE_TRIGGERS_DOWNGRADE:
            op.execute(sa.text(stmt.strip()))
    elif dialect == "postgresql":
        for stmt in PG_TRIGGERS_DOWNGRADE:
            op.execute(sa.text(stmt.strip()))

    op.drop_table("suite_snapshots")
    op.drop_table("test_suite_cases")
    op.drop_table("test_suites")
    op.drop_table("test_cases")

