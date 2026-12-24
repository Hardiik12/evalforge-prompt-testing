"""Database level immutability triggers for SQLite and PostgreSQL.

Revision ID: 002_triggers
Revises: 001_initial
Create Date: 2026-11-09 20:30:00.000000

"""
from typing import Sequence, Union

from alembic import op

revision: str = "002_triggers"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Individual SQLite Trigger Statements
SQLITE_TRIGGER_UPDATE = """
CREATE TRIGGER IF NOT EXISTS trg_prompt_versions_immutable_update
BEFORE UPDATE ON prompt_versions
FOR EACH ROW
WHEN OLD.status IN ('PUBLISHED', 'DEPRECATED')
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot update DEPRECATED prompt version.')
    WHERE OLD.status = 'DEPRECATED';

    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Published prompt version is immutable. No in-place modifications permitted.')
    WHERE OLD.status = 'PUBLISHED' AND NEW.status = 'PUBLISHED';

    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Invalid lifecycle transition from PUBLISHED. Only DEPRECATED is permitted.')
    WHERE OLD.status = 'PUBLISHED' AND NEW.status NOT IN ('PUBLISHED', 'DEPRECATED');

    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot modify protected content or metadata while deprecating prompt version.')
    WHERE OLD.status = 'PUBLISHED' AND NEW.status = 'DEPRECATED'
      AND (
          OLD.id IS NOT NEW.id
          OR OLD.prompt_family_id IS NOT NEW.prompt_family_id
          OR OLD.version_number IS NOT NEW.version_number
          OR OLD.prompt_fingerprint IS NOT NEW.prompt_fingerprint
          OR OLD.messages_template IS NOT NEW.messages_template
          OR OLD.variable_definitions IS NOT NEW.variable_definitions
          OR OLD.change_summary IS NOT NEW.change_summary
          OR OLD.created_at IS NOT NEW.created_at
          OR OLD.published_at IS NOT NEW.published_at
      );
END;
"""

SQLITE_TRIGGER_DRAFT_LIFECYCLE = """
CREATE TRIGGER IF NOT EXISTS trg_prompt_versions_draft_lifecycle
BEFORE UPDATE ON prompt_versions
FOR EACH ROW
WHEN OLD.status = 'DRAFT' AND NEW.status = 'DEPRECATED'
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Invalid lifecycle transition from DRAFT to DEPRECATED. Only PUBLISHED versions can be deprecated.');
END;
"""

SQLITE_TRIGGER_DELETE = """
CREATE TRIGGER IF NOT EXISTS trg_prompt_versions_immutable_delete
BEFORE DELETE ON prompt_versions
FOR EACH ROW
WHEN OLD.status IN ('PUBLISHED', 'DEPRECATED')
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot delete PUBLISHED or DEPRECATED prompt version.');
END;
"""

SQLITE_TRIGGER_FAMILY_DELETE = """
CREATE TRIGGER IF NOT EXISTS trg_prompt_families_immutable_delete
BEFORE DELETE ON prompt_families
FOR EACH ROW
WHEN EXISTS (
    SELECT 1 FROM prompt_versions 
    WHERE prompt_family_id = OLD.id 
      AND status IN ('PUBLISHED', 'DEPRECATED')
)
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot delete prompt family containing PUBLISHED or DEPRECATED versions.');
END;
"""

SQLITE_TRIGGERS_UPGRADE = [
    SQLITE_TRIGGER_UPDATE,
    SQLITE_TRIGGER_DRAFT_LIFECYCLE,
    SQLITE_TRIGGER_DELETE,
    SQLITE_TRIGGER_FAMILY_DELETE,
]

SQLITE_TRIGGERS_DOWNGRADE = [
    "DROP TRIGGER IF EXISTS trg_prompt_families_immutable_delete;",
    "DROP TRIGGER IF EXISTS trg_prompt_versions_immutable_delete;",
    "DROP TRIGGER IF EXISTS trg_prompt_versions_draft_lifecycle;",
    "DROP TRIGGER IF EXISTS trg_prompt_versions_immutable_update;",
]

# PostgreSQL Functions & Triggers (individual single statements for asyncpg compatibility)
PG_FN_MUTATION = """
CREATE OR REPLACE FUNCTION fn_prevent_prompt_version_mutation()
RETURNS TRIGGER AS $$
BEGIN
    IF OLD.status = 'DEPRECATED' THEN
        RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Cannot update DEPRECATED prompt version (%).', OLD.id;
    END IF;

    IF OLD.status = 'DRAFT' AND NEW.status = 'DEPRECATED' THEN
        RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Invalid lifecycle transition from DRAFT to DEPRECATED (%). Only PUBLISHED versions can be deprecated.', OLD.id;
    END IF;

    IF OLD.status = 'PUBLISHED' THEN
        IF NEW.status = 'PUBLISHED' THEN
            RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Published prompt version (%) is immutable. No in-place modifications permitted.', OLD.id;
        END IF;

        IF NEW.status != 'DEPRECATED' THEN
            RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Invalid lifecycle transition from PUBLISHED to (%). Only DEPRECATED is permitted.', NEW.status;
        END IF;

        IF (OLD.id IS DISTINCT FROM NEW.id) OR
           (OLD.prompt_family_id IS DISTINCT FROM NEW.prompt_family_id) OR
           (OLD.version_number IS DISTINCT FROM NEW.version_number) OR
           (OLD.prompt_fingerprint IS DISTINCT FROM NEW.prompt_fingerprint) OR
           (OLD.messages_template::text IS DISTINCT FROM NEW.messages_template::text) OR
           (OLD.variable_definitions::text IS DISTINCT FROM NEW.variable_definitions::text) OR
           (OLD.change_summary IS DISTINCT FROM NEW.change_summary) OR
           (OLD.created_at IS DISTINCT FROM NEW.created_at) OR
           (OLD.published_at IS DISTINCT FROM NEW.published_at) THEN
            RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Cannot modify protected content or metadata while deprecating prompt version (%).', OLD.id;
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

PG_TRG_UPDATE = """
CREATE TRIGGER trg_prompt_versions_immutable_update
BEFORE UPDATE ON prompt_versions
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_prompt_version_mutation();
"""

PG_FN_DELETE = """
CREATE OR REPLACE FUNCTION fn_prevent_prompt_version_deletion()
RETURNS TRIGGER AS $$
BEGIN
    IF OLD.status IN ('PUBLISHED', 'DEPRECATED') THEN
        RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Cannot delete % prompt version (%).', OLD.status, OLD.id;
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;
"""

PG_TRG_DELETE = """
CREATE TRIGGER trg_prompt_versions_immutable_delete
BEFORE DELETE ON prompt_versions
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_prompt_version_deletion();
"""

PG_FN_FAMILY_DELETE = """
CREATE OR REPLACE FUNCTION fn_prevent_prompt_family_deletion()
RETURNS TRIGGER AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM prompt_versions 
        WHERE prompt_family_id = OLD.id 
          AND status IN ('PUBLISHED', 'DEPRECATED')
    ) THEN
        RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Cannot delete prompt family (%) containing PUBLISHED or DEPRECATED versions.', OLD.id;
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;
"""

PG_TRG_FAMILY_DELETE = """
CREATE TRIGGER trg_prompt_families_immutable_delete
BEFORE DELETE ON prompt_families
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_prompt_family_deletion();
"""

PG_TRIGGERS_UPGRADE = [
    PG_FN_MUTATION,
    PG_TRG_UPDATE,
    PG_FN_DELETE,
    PG_TRG_DELETE,
    PG_FN_FAMILY_DELETE,
    PG_TRG_FAMILY_DELETE,
]

PG_TRIGGERS_DOWNGRADE = [
    "DROP TRIGGER IF EXISTS trg_prompt_families_immutable_delete ON prompt_families;",
    "DROP FUNCTION IF EXISTS fn_prevent_prompt_family_deletion();",
    "DROP TRIGGER IF EXISTS trg_prompt_versions_immutable_delete ON prompt_versions;",
    "DROP FUNCTION IF EXISTS fn_prevent_prompt_version_deletion();",
    "DROP TRIGGER IF EXISTS trg_prompt_versions_immutable_update ON prompt_versions;",
    "DROP FUNCTION IF EXISTS fn_prevent_prompt_version_mutation();",
]


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect == "postgresql":
        for stmt in PG_TRIGGERS_UPGRADE:
            op.execute(stmt.strip())
    else:
        for stmt in SQLITE_TRIGGERS_UPGRADE:
            op.execute(stmt.strip())


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect == "postgresql":
        for stmt in PG_TRIGGERS_DOWNGRADE:
            op.execute(stmt.strip())
    else:
        for stmt in SQLITE_TRIGGERS_DOWNGRADE:
            op.execute(stmt.strip())
