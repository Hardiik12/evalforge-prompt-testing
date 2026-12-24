"""Live integration and trigger validation tests against a real PostgreSQL 15+ database."""

import asyncio
import os

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

PG_TEST_URL = os.environ.get(
    "POSTGRES_TEST_URL",
    "postgresql+asyncpg://hardik@127.0.0.1:5432/evalforge_prompt_test_p04",
)


async def check_pg_available() -> bool:
    try:
        import asyncpg

        conn = await asyncpg.connect(
            "postgresql://hardik@127.0.0.1:5432/evalforge_prompt_test_p04", timeout=1.0
        )
        await conn.close()
        return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def pg_session() -> AsyncSession:
    """Provide an async session connected to the live PostgreSQL test database."""
    if not await check_pg_available():
        pytest.skip("PostgreSQL test instance is not reachable in current environment.")

    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        # Reset test tables to pristine state before test
        await session.execute(
            text(
                "TRUNCATE suite_snapshots, test_suite_cases, test_suites, test_cases, prompt_versions, prompt_families CASCADE;"
            )
        )
        await session.commit()
        yield session
    await engine.dispose()


@pytest.mark.anyio
async def test_pg_version_and_trigger_existence(pg_session: AsyncSession):
    """Verify live PostgreSQL server version and presence of immutability triggers."""
    res_ver = await pg_session.execute(text("SELECT version()"))
    ver_str = res_ver.scalar_one()
    assert "PostgreSQL" in ver_str

    # Query triggers from information_schema
    res_trg = await pg_session.execute(
        text(
            "SELECT trigger_name, event_manipulation, event_object_table FROM information_schema.triggers WHERE event_object_table IN ('prompt_versions', 'prompt_families')"
        )
    )
    triggers = res_trg.fetchall()
    trigger_names = [t[0] for t in triggers]

    assert "trg_prompt_versions_immutable_update" in trigger_names
    assert "trg_prompt_versions_immutable_delete" in trigger_names
    assert "trg_prompt_families_immutable_delete" in trigger_names


@pytest.mark.anyio
async def test_pg_raw_sql_update_rejection_on_published(pg_session: AsyncSession):
    """Verify PostgreSQL trigger rejects direct SQL UPDATE on published prompt versions."""
    fam_id = "pmt_pg_audit_01"
    ver_id = "ver_pg_audit_01"

    # Seed
    await pg_session.execute(
        text(
            "INSERT INTO prompt_families (id, slug, name, tags) VALUES (:id, 'pg-slug-01', 'PG Fam', '[]')"
        ),
        {"id": fam_id},
    )
    await pg_session.execute(
        text(
            "INSERT INTO prompt_versions (id, prompt_family_id, version_number, status, prompt_fingerprint, messages_template, variable_definitions, change_summary, created_at, published_at) "
            "VALUES (:vid, :fid, '1.0.0', 'PUBLISHED', 'fp_pg_01', '[]'::jsonb, '[]'::jsonb, 'Init', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"vid": ver_id, "fid": fam_id},
    )
    await pg_session.commit()

    # Attempt direct SQL UPDATE on published version
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await pg_session.execute(
            text(
                "UPDATE prompt_versions SET change_summary = 'Tampered via PG SQL' WHERE id = :vid"
            ),
            {"vid": ver_id},
        )
        await pg_session.commit()
    await pg_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_pg_raw_sql_delete_rejection_on_published(pg_session: AsyncSession):
    """Verify PostgreSQL trigger rejects direct SQL DELETE on published prompt versions."""
    fam_id = "pmt_pg_del_01"
    ver_id = "ver_pg_del_01"

    await pg_session.execute(
        text(
            "INSERT INTO prompt_families (id, slug, name, tags) VALUES (:id, 'pg-del-slug', 'PG Del Fam', '[]')"
        ),
        {"id": fam_id},
    )
    await pg_session.execute(
        text(
            "INSERT INTO prompt_versions (id, prompt_family_id, version_number, status, prompt_fingerprint, messages_template, variable_definitions, change_summary, created_at, published_at) "
            "VALUES (:vid, :fid, '1.0.0', 'PUBLISHED', 'fp_pg_del', '[]'::jsonb, '[]'::jsonb, 'Init', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"vid": ver_id, "fid": fam_id},
    )
    await pg_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await pg_session.execute(
            text("DELETE FROM prompt_versions WHERE id = :vid"), {"vid": ver_id}
        )
        await pg_session.commit()
    await pg_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_pg_family_delete_rejection_with_published_version(pg_session: AsyncSession):
    """Verify PostgreSQL trigger rejects deleting prompt family with published children."""
    fam_id = "pmt_pg_fdel_01"
    ver_id = "ver_pg_fdel_01"

    await pg_session.execute(
        text(
            "INSERT INTO prompt_families (id, slug, name, tags) VALUES (:id, 'pg-fdel-slug', 'PG FDel Fam', '[]')"
        ),
        {"id": fam_id},
    )
    await pg_session.execute(
        text(
            "INSERT INTO prompt_versions (id, prompt_family_id, version_number, status, prompt_fingerprint, messages_template, variable_definitions, change_summary, created_at, published_at) "
            "VALUES (:vid, :fid, '1.0.0', 'PUBLISHED', 'fp_pg_fdel', '[]'::jsonb, '[]'::jsonb, 'Init', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"vid": ver_id, "fid": fam_id},
    )
    await pg_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await pg_session.execute(
            text("DELETE FROM prompt_families WHERE id = :fid"), {"fid": fam_id}
        )
        await pg_session.commit()
    await pg_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_pg_lifecycle_transitions(pg_session: AsyncSession):
    """Verify lifecycle state transitions on real PostgreSQL."""
    fam_id = "pmt_pg_trans"
    ver_id = "ver_pg_trans"

    await pg_session.execute(
        text(
            "INSERT INTO prompt_families (id, slug, name, tags) VALUES (:id, 'pg-trans-slug', 'PG Trans Fam', '[]')"
        ),
        {"id": fam_id},
    )
    await pg_session.execute(
        text(
            "INSERT INTO prompt_versions (id, prompt_family_id, version_number, status, prompt_fingerprint, messages_template, variable_definitions, change_summary, created_at, published_at) "
            "VALUES (:vid, :fid, '1.0.0', 'DRAFT', 'fp_trans', '[]'::jsonb, '[]'::jsonb, 'Draft', CURRENT_TIMESTAMP, NULL)"
        ),
        {"vid": ver_id, "fid": fam_id},
    )
    await pg_session.commit()

    # DRAFT -> PUBLISHED (permitted)
    await pg_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = CURRENT_TIMESTAMP WHERE id = :vid"
        ),
        {"vid": ver_id},
    )
    await pg_session.commit()

    # PUBLISHED -> DRAFT (rejected)
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await pg_session.execute(
            text("UPDATE prompt_versions SET status = 'DRAFT' WHERE id = :vid"),
            {"vid": ver_id},
        )
        await pg_session.commit()
    await pg_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)

    # PUBLISHED -> DEPRECATED clean (permitted)
    await pg_session.execute(
        text("UPDATE prompt_versions SET status = 'DEPRECATED' WHERE id = :vid"),
        {"vid": ver_id},
    )
    await pg_session.commit()

    # DEPRECATED -> PUBLISHED (rejected)
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await pg_session.execute(
            text("UPDATE prompt_versions SET status = 'PUBLISHED' WHERE id = :vid"),
            {"vid": ver_id},
        )
        await pg_session.commit()
    await pg_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_pg_concurrent_publish_race(pg_session: AsyncSession):
    """Verify concurrent publish race behavior on live PostgreSQL using separate connections."""
    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    fam_id = "pmt_pg_concur"
    ver_id = "ver_pg_concur"

    async with session_factory() as s:
        await s.execute(
            text(
                "INSERT INTO prompt_families (id, slug, name, tags) VALUES (:id, 'pg-concur-slug', 'PG Concur Fam', '[]')"
            ),
            {"id": fam_id},
        )
        await s.execute(
            text(
                "INSERT INTO prompt_versions (id, prompt_family_id, version_number, status, prompt_fingerprint, messages_template, variable_definitions, change_summary, created_at, published_at) "
                "VALUES (:vid, :fid, '1.0.0', 'DRAFT', 'fp_concur', '[]'::jsonb, '[]'::jsonb, 'Draft', CURRENT_TIMESTAMP, NULL)"
            ),
            {"vid": ver_id, "fid": fam_id},
        )
        await s.commit()

    from app.services.prompt_service import PromptService

    async def try_publish():
        async with session_factory() as session:
            service = PromptService(session)
            return await service.publish_prompt_version(fam_id, "1.0.0")

    results = await asyncio.gather(
        try_publish(),
        try_publish(),
        return_exceptions=True,
    )

    successes = [r for r in results if not isinstance(r, Exception)]
    errors = [r for r in results if isinstance(r, Exception)]

    assert len(successes) == 1
    assert len(errors) == 1
    await engine.dispose()


@pytest.mark.anyio
async def test_pg_unique_constraint_enforcement(pg_session: AsyncSession):
    """Verify composite unique constraint (prompt_family_id, version_number) on PostgreSQL."""
    fam_id = "pmt_pg_unique"
    v1_id = "ver_pg_u1"
    v2_id = "ver_pg_u2"

    await pg_session.execute(
        text(
            "INSERT INTO prompt_families (id, slug, name, tags) VALUES (:id, 'pg-unique-slug', 'PG Unique Fam', '[]')"
        ),
        {"id": fam_id},
    )
    await pg_session.execute(
        text(
            "INSERT INTO prompt_versions (id, prompt_family_id, version_number, status, prompt_fingerprint, messages_template, variable_definitions, created_at) "
            "VALUES (:vid, :fid, '1.0.0', 'DRAFT', 'fp1', '[]'::jsonb, '[]'::jsonb, CURRENT_TIMESTAMP)"
        ),
        {"vid": v1_id, "fid": fam_id},
    )
    await pg_session.commit()

    # Attempt inserting duplicate version_number in same family
    with pytest.raises(IntegrityError):
        await pg_session.execute(
            text(
                "INSERT INTO prompt_versions (id, prompt_family_id, version_number, status, prompt_fingerprint, messages_template, variable_definitions, created_at) "
                "VALUES (:vid, :fid, '1.0.0', 'DRAFT', 'fp2', '[]'::jsonb, '[]'::jsonb, CURRENT_TIMESTAMP)"
            ),
            {"vid": v2_id, "fid": fam_id},
        )
        await pg_session.commit()
    await pg_session.rollback()
