"""Idempotency key unique constraint and historical execution pricing.

Revision ID: 005_idempotency
Revises: 004_execution
Create Date: 2026-11-10 15:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "005_idempotency"
down_revision: Union[str, None] = "004_execution"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add idempotency_key column to execution_runs
    op.add_column(
        "execution_runs",
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
    )
    # 2. Add unique index for atomic idempotency claiming
    op.create_index(
        "ix_execution_runs_idempotency_key",
        "execution_runs",
        ["idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_execution_runs_idempotency_key", table_name="execution_runs")
    op.drop_column("execution_runs", "idempotency_key")

