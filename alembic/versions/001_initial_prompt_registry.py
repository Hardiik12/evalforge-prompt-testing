"""Initial prompt registry schema.

Revision ID: 001_initial
Revises: None
Create Date: 2026-11-09 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "prompt_families",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("slug", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug", name="uq_prompt_families_slug"),
    )
    op.create_index("idx_prompt_families_slug", "prompt_families", ["slug"], unique=True)

    op.create_table(
        "prompt_versions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("prompt_family_id", sa.String(length=36), nullable=False),
        sa.Column("version_number", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="DRAFT", nullable=False),
        sa.Column("prompt_fingerprint", sa.String(length=96), nullable=False),
        sa.Column("messages_template", sa.JSON(), nullable=False),
        sa.Column("variable_definitions", sa.JSON(), nullable=False),
        sa.Column("change_summary", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["prompt_family_id"],
            ["prompt_families.id"],
            name="fk_prompt_versions_prompt_family_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("prompt_family_id", "version_number", name="uq_family_version"),
    )
    op.create_index("idx_prompt_versions_family", "prompt_versions", ["prompt_family_id"])
    op.create_index("idx_prompt_versions_fingerprint", "prompt_versions", ["prompt_fingerprint"])
    op.create_index(
        "idx_prompt_versions_family_version",
        "prompt_versions",
        ["prompt_family_id", "version_number"],
    )


def downgrade() -> None:
    op.drop_index("idx_prompt_versions_family_version", table_name="prompt_versions")
    op.drop_index("idx_prompt_versions_fingerprint", table_name="prompt_versions")
    op.drop_index("idx_prompt_versions_family", table_name="prompt_versions")
    op.drop_table("prompt_versions")
    op.drop_index("idx_prompt_families_slug", table_name="prompt_families")
    op.drop_table("prompt_families")

