"""Live integration and trigger immutability tests for Dataset Registry on real PostgreSQL 15+."""

import asyncio
import os

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.models.dataset import SuiteSnapshot
from app.schemas.dataset import TestCaseCreate, TestCaseUpdate, TestSuiteCreate
from app.services.dataset_service import DatasetService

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
        await session.execute(
            text("TRUNCATE suite_snapshots, test_suite_cases, test_suites, test_cases CASCADE;")
        )
        await session.commit()
        yield session
    await engine.dispose()


@pytest.mark.anyio
async def test_pg_dataset_triggers_exist(pg_session: AsyncSession):
    """Verify PostgreSQL information_schema contains the dataset immutability triggers."""
    res = await pg_session.execute(
        text(
            "SELECT trigger_name, event_manipulation, event_object_table FROM information_schema.triggers WHERE event_object_table IN ('suite_snapshots', 'test_suites')"
        )
    )
    triggers = res.fetchall()
    trigger_names = [t[0] for t in triggers]

    assert "trg_suite_snapshots_immutable_update" in trigger_names
    assert "trg_suite_snapshots_immutable_delete" in trigger_names
    assert "trg_test_suites_immutable_delete" in trigger_names


@pytest.mark.anyio
async def test_pg_snapshot_raw_sql_update_rejection(pg_session: AsyncSession):
    """Verify direct SQL UPDATE on suite_snapshots is rejected by PostgreSQL trigger."""
    # Seed suite and snapshot
    await pg_session.execute(
        text(
            "INSERT INTO test_suites (id, name, tags) VALUES ('ts_pg_01', 'PG Suite', '[]'::jsonb)"
        )
    )
    await pg_session.execute(
        text(
            "INSERT INTO suite_snapshots (id, suite_id, snapshot_version, snapshot_fingerprint, snapshot_content, case_count, provenance_metadata, created_at) "
            "VALUES ('snp_pg_01', 'ts_pg_01', 1, 'DATASET_V1:dummy', '{\"cases\":[]}'::jsonb, 0, '{}'::jsonb, CURRENT_TIMESTAMP)"
        )
    )
    await pg_session.commit()

    # Attempt direct SQL UPDATE
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await pg_session.execute(
            text(
                "UPDATE suite_snapshots SET snapshot_fingerprint = 'tampered' WHERE id = 'snp_pg_01'"
            )
        )
        await pg_session.commit()
    await pg_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_pg_snapshot_raw_sql_delete_rejection(pg_session: AsyncSession):
    """Verify direct SQL DELETE on suite_snapshots is rejected by PostgreSQL trigger."""
    await pg_session.execute(
        text(
            "INSERT INTO test_suites (id, name, tags) VALUES ('ts_pg_del', 'PG Suite', '[]'::jsonb)"
        )
    )
    await pg_session.execute(
        text(
            "INSERT INTO suite_snapshots (id, suite_id, snapshot_version, snapshot_fingerprint, snapshot_content, case_count, provenance_metadata, created_at) "
            "VALUES ('snp_pg_del', 'ts_pg_del', 1, 'DATASET_V1:dummy', '{\"cases\":[]}'::jsonb, 0, '{}'::jsonb, CURRENT_TIMESTAMP)"
        )
    )
    await pg_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await pg_session.execute(text("DELETE FROM suite_snapshots WHERE id = 'snp_pg_del'"))
        await pg_session.commit()
    await pg_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_pg_test_suite_delete_with_snapshots_rejection(pg_session: AsyncSession):
    """Verify deleting a test suite that contains snapshots is rejected by PostgreSQL trigger."""
    await pg_session.execute(
        text(
            "INSERT INTO test_suites (id, name, tags) VALUES ('ts_pg_cascade', 'PG Suite', '[]'::jsonb)"
        )
    )
    await pg_session.execute(
        text(
            "INSERT INTO suite_snapshots (id, suite_id, snapshot_version, snapshot_fingerprint, snapshot_content, case_count, provenance_metadata, created_at) "
            "VALUES ('snp_pg_cas', 'ts_pg_cascade', 1, 'DATASET_V1:dummy', '{\"cases\":[]}'::jsonb, 0, '{}'::jsonb, CURRENT_TIMESTAMP)"
        )
    )
    await pg_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await pg_session.execute(text("DELETE FROM test_suites WHERE id = 'ts_pg_cascade'"))
        await pg_session.commit()
    await pg_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_pg_dataset_lifecycle_and_verification(pg_session: AsyncSession):
    """Execute end-to-end dataset lifecycle on live PostgreSQL."""
    service = DatasetService(pg_session)

    suite = await service.create_test_suite(
        TestSuiteCreate(name="Live PG Suite", tags=["postgres"])
    )
    tc = await service.create_test_case(
        TestCaseCreate(
            name="PG Case 1",
            input_variables={"query": "test postgres"},
            expected_outcomes={"exact": "success"},
        )
    )
    await service.add_case_to_suite(suite.id, tc.id)

    # Create snapshot
    snap = await service.create_snapshot(suite.id, metadata={"db": "postgresql-18.3"})
    assert snap.snapshot_version == 1
    assert snap.snapshot_fingerprint.startswith("DATASET_V1:")
    assert snap.case_count == 1

    # Verify snapshot
    verify_result = await service.verify_snapshot_fingerprint(snap.id)
    assert verify_result.is_valid
    assert verify_result.stored_fingerprint == snap.snapshot_fingerprint


@pytest.mark.anyio
async def test_pg_concurrent_snapshot_creation(pg_session: AsyncSession):
    """Verify concurrent snapshot creation on PostgreSQL serializes via FOR UPDATE."""
    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as s:
        service = DatasetService(s)
        suite = await service.create_test_suite(TestSuiteCreate(name="Concurrent PG Suite"))
        tc = await service.create_test_case(
            TestCaseCreate(name="Case Concur", input_variables={"k": "v"})
        )
        await service.add_case_to_suite(suite.id, tc.id)
        suite_id = suite.id

    async def try_create_snapshot():
        async with session_factory() as s:
            ds = DatasetService(s)
            return await ds.create_snapshot(suite_id, fingerprint_version="V2")

    results = await asyncio.gather(
        try_create_snapshot(),
        try_create_snapshot(),
        return_exceptions=True,
    )

    successes = [r for r in results if not isinstance(r, Exception)]
    assert len(successes) == 2, (
        f"Expected both snapshots to succeed via FOR UPDATE serialization, errors: {[r for r in results if isinstance(r, Exception)]}"
    )
    versions = {s.snapshot_version for s in successes}
    assert versions == {1, 2}

    # Verify both snapshots are cryptographically valid
    async with session_factory() as s:
        ds = DatasetService(s)
        for snap in successes:
            v_res = await ds.verify_snapshot_fingerprint(snap.id)
            assert v_res.is_valid is True

    await engine.dispose()


@pytest.mark.anyio
async def test_pg_race_case_update_vs_snapshot_creation(pg_session: AsyncSession):
    """Race condition test: Case update versus snapshot creation on PostgreSQL.

    Verifies point-in-time consistency: snapshot is never torn. Fingerprint matches
    exact frozen content whether before or after update.
    """
    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as s:
        srv = DatasetService(s)
        suite = await srv.create_test_suite(TestSuiteCreate(name="PG Race Update Suite"))
        tc = await srv.create_test_case(
            TestCaseCreate(name="PG Case Initial", input_variables={"param": "v1"})
        )
        await srv.add_case_to_suite(suite.id, tc.id)
        suite_id, case_id = suite.id, tc.id

    async def do_snapshot():
        async with session_factory() as s:
            return await DatasetService(s).create_snapshot(suite_id, fingerprint_version="V2")

    async def do_update():
        async with session_factory() as s:
            return await DatasetService(s).update_test_case(
                case_id, TestCaseUpdate(name="PG Case Updated", input_variables={"param": "v2"})
            )

    results = await asyncio.gather(do_snapshot(), do_update(), return_exceptions=True)
    successes = [r for r in results if not isinstance(r, Exception)]
    assert len(successes) == 2, (
        f"Operations failed: {[r for r in results if isinstance(r, Exception)]}"
    )

    snapshots = [r for r in successes if isinstance(r, SuiteSnapshot)]
    assert len(snapshots) == 1
    snap = snapshots[0]
    async with session_factory() as s:
        v_res = await DatasetService(s).verify_snapshot_fingerprint(snap.id)
        assert v_res.is_valid is True

    snap_case = snap.snapshot_content["cases"][0]
    if snap_case["name"] == "PG Case Initial":
        assert snap_case["input_variables"]["param"] == "v1"
    else:
        assert snap_case["name"] == "PG Case Updated"
        assert snap_case["input_variables"]["param"] == "v2"

    await engine.dispose()


@pytest.mark.anyio
async def test_pg_race_membership_addition_vs_snapshot_creation(pg_session: AsyncSession):
    """Race condition test: Membership addition versus snapshot creation on PostgreSQL.

    Verifies point-in-time consistency: snapshot contains either 1 or 2 cases coherently,
    and cryptographic verification succeeds.
    """
    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as s:
        srv = DatasetService(s)
        suite = await srv.create_test_suite(TestSuiteCreate(name="PG Race Add Suite"))
        tc1 = await srv.create_test_case(TestCaseCreate(name="C1", input_variables={"x": 1}))
        tc2 = await srv.create_test_case(TestCaseCreate(name="C2", input_variables={"x": 2}))
        await srv.add_case_to_suite(suite.id, tc1.id)
        suite_id, tc2_id = suite.id, tc2.id

    async def do_snapshot():
        async with session_factory() as s:
            return await DatasetService(s).create_snapshot(suite_id, fingerprint_version="V2")

    async def do_add():
        async with session_factory() as s:
            return await DatasetService(s).add_case_to_suite(suite_id, tc2_id)

    results = await asyncio.gather(do_snapshot(), do_add(), return_exceptions=True)
    successes = [r for r in results if not isinstance(r, Exception)]
    assert len(successes) == 2, (
        f"Operations failed: {[r for r in results if isinstance(r, Exception)]}"
    )

    snapshots = [r for r in successes if isinstance(r, SuiteSnapshot)]
    assert len(snapshots) == 1
    snap = snapshots[0]
    async with session_factory() as s:
        v_res = await DatasetService(s).verify_snapshot_fingerprint(snap.id)
        assert v_res.is_valid is True
    assert snap.case_count in (1, 2)
    assert len(snap.snapshot_content["cases"]) == snap.case_count

    await engine.dispose()


@pytest.mark.anyio
async def test_pg_race_membership_removal_vs_snapshot_creation(pg_session: AsyncSession):
    """Race condition test: Membership removal versus snapshot creation on PostgreSQL.

    Verifies point-in-time consistency: snapshot contains either 2 or 1 cases coherently,
    with matching verification.
    """
    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as s:
        srv = DatasetService(s)
        suite = await srv.create_test_suite(TestSuiteCreate(name="PG Race Remove Suite"))
        tc1 = await srv.create_test_case(TestCaseCreate(name="C1", input_variables={"x": 1}))
        tc2 = await srv.create_test_case(TestCaseCreate(name="C2", input_variables={"x": 2}))
        await srv.add_case_to_suite(suite.id, tc1.id)
        await srv.add_case_to_suite(suite.id, tc2.id)
        suite_id, tc2_id = suite.id, tc2.id

    async def do_snapshot():
        async with session_factory() as s:
            return await DatasetService(s).create_snapshot(suite_id, fingerprint_version="V2")

    async def do_remove():
        async with session_factory() as s:
            return await DatasetService(s).remove_case_from_suite(suite_id, tc2_id)

    results = await asyncio.gather(do_snapshot(), do_remove(), return_exceptions=True)
    successes = [r for r in results if not isinstance(r, Exception)]
    assert len(successes) == 2, (
        f"Operations failed: {[r for r in results if isinstance(r, Exception)]}"
    )

    snapshots = [r for r in successes if isinstance(r, SuiteSnapshot)]
    assert len(snapshots) == 1
    snap = snapshots[0]
    async with session_factory() as s:
        v_res = await DatasetService(s).verify_snapshot_fingerprint(snap.id)
        assert v_res.is_valid is True
    assert snap.case_count in (1, 2)

    await engine.dispose()


@pytest.mark.anyio
async def test_pg_race_membership_reordering_vs_snapshot_creation(pg_session: AsyncSession):
    """Race condition test: Membership reordering versus snapshot creation on PostgreSQL.

    Verifies that reordering vs snapshot never tears or corrupts snapshot contents.
    """
    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as s:
        srv = DatasetService(s)
        suite = await srv.create_test_suite(TestSuiteCreate(name="PG Race Reorder Suite"))
        tc1 = await srv.create_test_case(TestCaseCreate(name="C1", input_variables={"x": 1}))
        tc2 = await srv.create_test_case(TestCaseCreate(name="C2", input_variables={"x": 2}))
        await srv.add_case_to_suite(suite.id, tc1.id, order_index=0)
        await srv.add_case_to_suite(suite.id, tc2.id, order_index=1)
        suite_id, tc1_id, tc2_id = suite.id, tc1.id, tc2.id

    async def do_snapshot():
        async with session_factory() as s:
            return await DatasetService(s).create_snapshot(suite_id, fingerprint_version="V2")

    async def do_reorder():
        async with session_factory() as s:
            return await DatasetService(s).reorder_suite_cases(suite_id, [tc2_id, tc1_id])

    results = await asyncio.gather(do_snapshot(), do_reorder(), return_exceptions=True)
    successes = [r for r in results if not isinstance(r, Exception)]
    assert len(successes) == 2, (
        f"Operations failed: {[r for r in results if isinstance(r, Exception)]}"
    )

    snapshots = [r for r in successes if isinstance(r, SuiteSnapshot)]
    assert len(snapshots) == 1
    snap = snapshots[0]
    async with session_factory() as s:
        v_res = await DatasetService(s).verify_snapshot_fingerprint(snap.id)
        assert v_res.is_valid is True
    assert snap.case_count == 2
    cases = snap.snapshot_content["cases"]
    assert len(cases) == 2

    await engine.dispose()


@pytest.mark.anyio
async def test_pg_dataset_v2_provenance_and_verification(pg_session: AsyncSession):
    """Verify DATASET_V2 snapshot creation, formal ProvenanceManifest, and row-locking on PostgreSQL."""
    service = DatasetService(pg_session)

    suite = await service.create_test_suite(
        TestSuiteCreate(
            name="PG V2 Suite", description="PostgreSQL V2 Verification", tags=["v2", "postgres"]
        )
    )
    tc1 = await service.create_test_case(
        TestCaseCreate(name="PG Case A", input_variables={"k": 10}, metadata={"tier": "gold"})
    )
    tc2 = await service.create_test_case(
        TestCaseCreate(name="PG Case B", input_variables={"k": 20}, metadata={"tier": "silver"})
    )
    await service.add_case_to_suite(suite.id, tc1.id)
    await service.add_case_to_suite(suite.id, tc2.id)

    # 1. Create V2 snapshot
    snap1 = await service.create_snapshot(
        suite.id,
        metadata={"environment": "production-pg"},
        fingerprint_version="V2",
        created_by="pg_tester@evalforge.ai",
    )
    assert snap1.snapshot_version == 1
    assert snap1.snapshot_fingerprint.startswith("DATASET_V2:")
    prov = snap1.provenance_metadata
    assert prov["fingerprint_algorithm"] == "DATASET_V2"
    assert prov["created_by"] == "pg_tester@evalforge.ai"
    assert prov["environment"] == "production-pg"
    assert "container_metadata_hash" in prov

    # 2. Verify snapshot
    v_res = await service.verify_snapshot_fingerprint(snap1.id)
    assert v_res.is_valid is True
    assert v_res.container_metadata_valid is True
    assert v_res.stored_fingerprint == snap1.snapshot_fingerprint
