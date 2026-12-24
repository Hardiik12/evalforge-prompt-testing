"""Database connection and async session management."""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.db.base import Base


def create_engine_and_factory(
    db_url: str | None = None,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create an async SQLAlchemy engine and session factory based on the URL."""
    url = db_url or settings.DATABASE_URL
    is_sqlite = url.startswith("sqlite")
    is_memory = ":memory:" in url

    connect_args = {}
    engine_kwargs = {"echo": False}

    if is_sqlite:
        connect_args["check_same_thread"] = False
        if is_memory:
            engine_kwargs["poolclass"] = StaticPool

    engine = create_async_engine(
        url,
        connect_args=connect_args,
        **engine_kwargs,
    )

    if is_sqlite:
        from sqlalchemy import event

        @event.listens_for(engine.sync_engine, "connect")
        def set_sqlite_pragma(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    return engine, session_factory


# Default application engine and factory
engine, AsyncSessionLocal = create_engine_and_factory()


SQLITE_TRIGGERS = [
    """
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
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_prompt_versions_draft_lifecycle
    BEFORE UPDATE ON prompt_versions
    FOR EACH ROW
    WHEN OLD.status = 'DRAFT' AND NEW.status = 'DEPRECATED'
    BEGIN
        SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Invalid lifecycle transition from DRAFT to DEPRECATED. Only PUBLISHED versions can be deprecated.');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_prompt_versions_immutable_delete
    BEFORE DELETE ON prompt_versions
    FOR EACH ROW
    WHEN OLD.status IN ('PUBLISHED', 'DEPRECATED')
    BEGIN
        SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot delete PUBLISHED or DEPRECATED prompt version.');
    END;
    """,
    """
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
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_prevent_suite_snapshot_update
    BEFORE UPDATE ON suite_snapshots
    FOR EACH ROW
    BEGIN
        SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Suite snapshots are permanently immutable and cannot be updated.');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_prevent_suite_snapshot_delete
    BEFORE DELETE ON suite_snapshots
    FOR EACH ROW
    BEGIN
        SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Suite snapshots are permanently immutable and cannot be deleted.');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_prevent_test_suite_delete_with_snapshots
    BEFORE DELETE ON test_suites
    FOR EACH ROW
    WHEN (EXISTS (SELECT 1 FROM suite_snapshots WHERE suite_id = OLD.id))
    BEGIN
        SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot delete test suite containing immutable snapshots.');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_prevent_execution_run_terminal_update
    BEFORE UPDATE ON execution_runs
    FOR EACH ROW
    WHEN OLD.status IN ('COMPLETED', 'COMPLETED_WITH_FAILURES', 'FAILED', 'CANCELLED')
    BEGIN
        SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: ExecutionRun is in a terminal state and cannot be modified.');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_prevent_prompt_version_delete_with_executions
    BEFORE DELETE ON prompt_versions
    FOR EACH ROW
    WHEN (EXISTS (SELECT 1 FROM execution_runs WHERE prompt_version_id = OLD.id))
    BEGIN
        SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot delete prompt version referenced by historical execution runs.');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_prevent_suite_snapshot_delete_with_executions
    BEFORE DELETE ON suite_snapshots
    FOR EACH ROW
    WHEN (EXISTS (SELECT 1 FROM execution_runs WHERE snapshot_id = OLD.id))
    BEGIN
        SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot delete suite snapshot referenced by historical execution runs.');
    END;
    """,
]


async def init_db(target_engine: AsyncEngine | None = None) -> None:
    """Initialize database tables and immutability triggers for testing or local development."""
    eng = target_engine or engine
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        dialect = conn.dialect.name
        if dialect == "sqlite":
            for trigger_sql in SQLITE_TRIGGERS:
                await conn.exec_driver_sql(trigger_sql.strip())


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async database session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
