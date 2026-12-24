"""Execution runs, case results, provider attempts, assertions, and audit events.

Revision ID: 004_execution
Revises: 003_dataset
Create Date: 2026-11-10 03:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "004_execution"
down_revision: Union[str, None] = "003_dataset"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# -----------------------------------------------------------------------------
# SQLite Triggers
# -----------------------------------------------------------------------------
SQLITE_RUN_TERMINAL_UPDATE = """
CREATE TRIGGER IF NOT EXISTS trg_prevent_execution_run_terminal_update
BEFORE UPDATE ON execution_runs
FOR EACH ROW
WHEN OLD.status IN ('COMPLETED', 'COMPLETED_WITH_FAILURES', 'FAILED', 'CANCELLED')
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: ExecutionRun is in a terminal state and cannot be modified.');
END;
"""

SQLITE_PROMPT_VERSION_DELETE_RESTRICT = """
CREATE TRIGGER IF NOT EXISTS trg_prevent_prompt_version_delete_with_executions
BEFORE DELETE ON prompt_versions
FOR EACH ROW
WHEN (EXISTS (SELECT 1 FROM execution_runs WHERE prompt_version_id = OLD.id))
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot delete prompt version referenced by historical execution runs.');
END;
"""

SQLITE_SNAPSHOT_DELETE_RESTRICT = """
CREATE TRIGGER IF NOT EXISTS trg_prevent_suite_snapshot_delete_with_executions
BEFORE DELETE ON suite_snapshots
FOR EACH ROW
WHEN (EXISTS (SELECT 1 FROM execution_runs WHERE snapshot_id = OLD.id))
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot delete suite snapshot referenced by historical execution runs.');
END;
"""

SQLITE_TRIGGERS_UPGRADE = [
    SQLITE_RUN_TERMINAL_UPDATE,
    SQLITE_PROMPT_VERSION_DELETE_RESTRICT,
    SQLITE_SNAPSHOT_DELETE_RESTRICT,
]

SQLITE_TRIGGERS_DOWNGRADE = [
    "DROP TRIGGER IF EXISTS trg_prevent_execution_run_terminal_update;",
    "DROP TRIGGER IF EXISTS trg_prevent_prompt_version_delete_with_executions;",
    "DROP TRIGGER IF EXISTS trg_prevent_suite_snapshot_delete_with_executions;",
]

# -----------------------------------------------------------------------------
# PostgreSQL Triggers
# -----------------------------------------------------------------------------
PG_FN_RUN_TERMINAL_MUTATION = """
CREATE OR REPLACE FUNCTION fn_prevent_execution_run_terminal_update()
RETURNS TRIGGER AS $$
BEGIN
    IF OLD.status IN ('COMPLETED', 'COMPLETED_WITH_FAILURES', 'FAILED', 'CANCELLED') THEN
        RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: ExecutionRun % is in terminal state % and cannot be modified.', OLD.id, OLD.status;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

PG_TRG_RUN_TERMINAL_UPDATE = """
CREATE TRIGGER trg_execution_runs_terminal_update
BEFORE UPDATE ON execution_runs
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_execution_run_terminal_update();
"""

PG_FN_PROMPT_VERSION_DELETE_RESTRICT = """
CREATE OR REPLACE FUNCTION fn_prevent_prompt_version_delete_with_executions()
RETURNS TRIGGER AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM execution_runs WHERE prompt_version_id = OLD.id) THEN
        RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Cannot delete prompt version (%) referenced by historical execution runs.', OLD.id;
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;
"""

PG_TRG_PROMPT_VERSION_DELETE = """
CREATE TRIGGER trg_prompt_versions_execution_delete
BEFORE DELETE ON prompt_versions
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_prompt_version_delete_with_executions();
"""

PG_FN_SNAPSHOT_DELETE_RESTRICT = """
CREATE OR REPLACE FUNCTION fn_prevent_suite_snapshot_delete_with_executions()
RETURNS TRIGGER AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM execution_runs WHERE snapshot_id = OLD.id) THEN
        RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Cannot delete suite snapshot (%) referenced by historical execution runs.', OLD.id;
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;
"""

PG_TRG_SNAPSHOT_DELETE = """
CREATE TRIGGER trg_suite_snapshots_execution_delete
BEFORE DELETE ON suite_snapshots
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_suite_snapshot_delete_with_executions();
"""

PG_TRIGGERS_UPGRADE = [
    PG_FN_RUN_TERMINAL_MUTATION,
    PG_TRG_RUN_TERMINAL_UPDATE,
    PG_FN_PROMPT_VERSION_DELETE_RESTRICT,
    PG_TRG_PROMPT_VERSION_DELETE,
    PG_FN_SNAPSHOT_DELETE_RESTRICT,
    PG_TRG_SNAPSHOT_DELETE,
]

PG_TRIGGERS_DOWNGRADE = [
    "DROP TRIGGER IF EXISTS trg_suite_snapshots_execution_delete ON suite_snapshots;",
    "DROP FUNCTION IF EXISTS fn_prevent_suite_snapshot_delete_with_executions();",
    "DROP TRIGGER IF EXISTS trg_prompt_versions_execution_delete ON prompt_versions;",
    "DROP FUNCTION IF EXISTS fn_prevent_prompt_version_delete_with_executions();",
    "DROP TRIGGER IF EXISTS trg_execution_runs_terminal_update ON execution_runs;",
    "DROP FUNCTION IF EXISTS fn_prevent_execution_run_terminal_update();",
]


def upgrade() -> None:
    # 1. execution_runs
    op.create_table(
        "execution_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("parent_execution_id", sa.String(length=36), nullable=True),
        sa.Column("prompt_family_id", sa.String(length=36), nullable=False),
        sa.Column("prompt_version_id", sa.String(length=36), nullable=False),
        sa.Column("prompt_fingerprint", sa.String(length=80), nullable=False),
        sa.Column("prompt_fingerprint_version", sa.String(length=20), nullable=False, server_default="PROMPT_V2"),
        sa.Column("suite_id", sa.String(length=36), nullable=False),
        sa.Column("snapshot_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_fingerprint", sa.String(length=80), nullable=False),
        sa.Column("dataset_fingerprint_version", sa.String(length=20), nullable=False, server_default="DATASET_V2"),
        sa.Column("execution_fingerprint", sa.String(length=80), nullable=False),
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("execution_config", sa.JSON(), nullable=False),
        sa.Column("assertion_config", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="QUEUED"),
        sa.Column("max_budget_usd", sa.Numeric(precision=10, scale=6), nullable=True),
        sa.Column("reserved_budget_usd", sa.Numeric(precision=10, scale=6), nullable=False, server_default="0.000000"),
        sa.Column("actual_cost_usd", sa.Numeric(precision=10, scale=6), nullable=False, server_default="0.000000"),
        sa.Column("total_input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancellation_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_code", sa.String(length=50), nullable=True),
        sa.Column("failure_summary", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["parent_execution_id"], ["execution_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["prompt_version_id"], ["prompt_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["suite_snapshots.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_execution_runs_prompt_ver", "execution_runs", ["prompt_version_id"])
    op.create_index("idx_execution_runs_snapshot", "execution_runs", ["snapshot_id"])
    op.create_index("idx_execution_runs_status", "execution_runs", ["status"])
    op.create_index("idx_execution_runs_created_at", "execution_runs", ["created_at"])
    op.create_index("idx_execution_runs_fingerprint", "execution_runs", ["execution_fingerprint"])

    # 2. execution_case_results
    op.create_table(
        "execution_case_results",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("execution_run_id", sa.String(length=36), nullable=False),
        sa.Column("test_case_source_id", sa.String(length=36), nullable=False),
        sa.Column("case_order", sa.Integer(), nullable=False),
        sa.Column("rendered_prompt", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="QUEUED"),
        sa.Column("response_content", sa.Text(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("estimated_cost_usd", sa.Numeric(precision=10, scale=6), nullable=False, server_default="0.000000"),
        sa.Column("actual_cost_usd", sa.Numeric(precision=10, scale=6), nullable=False, server_default="0.000000"),
        sa.Column("failure_code", sa.String(length=50), nullable=True),
        sa.Column("failure_summary", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["execution_run_id"], ["execution_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("execution_run_id", "test_case_source_id", name="uq_run_case_source"),
    )
    op.create_index("idx_ecr_run_order", "execution_case_results", ["execution_run_id", "case_order"])
    op.create_index("idx_ecr_case_source", "execution_case_results", ["test_case_source_id"])
    op.create_index("idx_ecr_status", "execution_case_results", ["status"])

    # 3. provider_attempts
    op.create_table(
        "provider_attempts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("execution_case_result_id", sa.String(length=36), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("provider_request_id", sa.String(length=100), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("error_category", sa.String(length=50), nullable=True),
        sa.Column("retryable", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ambiguous_outcome", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("estimated_cost_usd", sa.Numeric(precision=10, scale=6), nullable=False, server_default="0.000000"),
        sa.Column("actual_cost_usd", sa.Numeric(precision=10, scale=6), nullable=False, server_default="0.000000"),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["execution_case_result_id"], ["execution_case_results.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("execution_case_result_id", "attempt_number", name="uq_case_attempt_num"),
    )
    op.create_index("idx_att_case_res", "provider_attempts", ["execution_case_result_id"])

    # 4. assertion_results
    op.create_table(
        "assertion_results",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("execution_case_result_id", sa.String(length=36), nullable=False),
        sa.Column("assertion_type", sa.String(length=50), nullable=False),
        sa.Column("assertion_specification", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("expected_value", sa.JSON(), nullable=True),
        sa.Column("actual_value", sa.JSON(), nullable=True),
        sa.Column("failure_message", sa.Text(), nullable=True),
        sa.Column("execution_duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["execution_case_result_id"], ["execution_case_results.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_asr_case_res", "assertion_results", ["execution_case_result_id"])
    op.create_index("idx_asr_type", "assertion_results", ["assertion_type"])

    # 5. execution_events
    op.create_table(
        "execution_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("execution_run_id", sa.String(length=36), nullable=False),
        sa.Column("execution_case_result_id", sa.String(length=36), nullable=True),
        sa.Column("event_type", sa.String(length=50), nullable=False),
        sa.Column("event_data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["execution_run_id"], ["execution_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["execution_case_result_id"], ["execution_case_results.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_evt_run_id", "execution_events", ["execution_run_id"])
    op.create_index("idx_evt_case_res", "execution_events", ["execution_case_result_id"])
    op.create_index("idx_evt_type", "execution_events", ["event_type"])

    # Apply database-specific triggers
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        for stmt in SQLITE_TRIGGERS_UPGRADE:
            op.execute(sa.text(stmt))
    elif bind.dialect.name == "postgresql":
        for stmt in PG_TRIGGERS_UPGRADE:
            op.execute(sa.text(stmt))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        for stmt in SQLITE_TRIGGERS_DOWNGRADE:
            op.execute(sa.text(stmt))
    elif bind.dialect.name == "postgresql":
        for stmt in PG_TRIGGERS_DOWNGRADE:
            op.execute(sa.text(stmt))

    op.drop_table("execution_events")
    op.drop_table("assertion_results")
    op.drop_table("provider_attempts")
    op.drop_table("execution_case_results")
    op.drop_table("execution_runs")
