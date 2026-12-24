"""Concurrency, point-in-time consistency, and race condition tests for Suite Snapshots."""

import asyncio

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models.dataset import SuiteSnapshot
from app.schemas.dataset import TestCaseCreate, TestCaseUpdate, TestSuiteCreate
from app.services.dataset_service import DatasetService


@pytest.mark.anyio
async def test_snapshot_freezes_point_in_time_state_against_case_mutations(
    db_session: AsyncSession,
):
    """Verify modifying a member test case after snapshot creation does not alter frozen snapshot content."""
    service = DatasetService(db_session)

    suite = await service.create_test_suite(TestSuiteCreate(name="Freeze Suite"))
    tc = await service.create_test_case(
        TestCaseCreate(
            name="Initial Name",
            input_variables={"param": "initial_value"},
            expected_outcomes={"result": "initial_outcome"},
            metadata={"version": 1},
        )
    )
    await service.add_case_to_suite(suite.id, tc.id)

    # 1. Create snapshot
    snapshot = await service.create_snapshot(suite.id, fingerprint_version="V2")
    orig_fingerprint = snapshot.snapshot_fingerprint
    frozen_case = snapshot.snapshot_content["cases"][0]
    assert frozen_case["name"] == "Initial Name"
    assert frozen_case["input_variables"]["param"] == "initial_value"

    # 2. Mutate live test case
    await service.update_test_case(
        tc.id,
        TestCaseUpdate(
            name="Mutated Name",
            input_variables={"param": "mutated_value"},
            expected_outcomes={"result": "mutated_outcome"},
            metadata={"version": 2},
        ),
    )

    # 3. Reload snapshot and verify frozen integrity
    reloaded_snap = await service.get_snapshot(snapshot.id)
    assert reloaded_snap.snapshot_fingerprint == orig_fingerprint
    reloaded_case = reloaded_snap.snapshot_content["cases"][0]
    assert reloaded_case["name"] == "Initial Name"
    assert reloaded_case["input_variables"]["param"] == "initial_value"
    assert reloaded_case["expected_outcomes"]["result"] == "initial_outcome"


@pytest.mark.anyio
async def test_snapshot_freezes_membership_against_addition_and_removal(db_session: AsyncSession):
    """Verify adding or removing suite cases after snapshot creation preserves the frozen snapshot."""
    service = DatasetService(db_session)

    suite = await service.create_test_suite(TestSuiteCreate(name="Membership Isolation Suite"))
    tc1 = await service.create_test_case(TestCaseCreate(name="Member 1", input_variables={"k": 1}))
    tc2 = await service.create_test_case(TestCaseCreate(name="Member 2", input_variables={"k": 2}))
    await service.add_case_to_suite(suite.id, tc1.id)
    await service.add_case_to_suite(suite.id, tc2.id)

    # Freeze snapshot at 2 cases
    snap = await service.create_snapshot(suite.id, fingerprint_version="V2")
    assert snap.case_count == 2
    assert len(snap.snapshot_content["cases"]) == 2

    # Add a third case to live suite
    tc3 = await service.create_test_case(TestCaseCreate(name="Member 3", input_variables={"k": 3}))
    await service.add_case_to_suite(suite.id, tc3.id)

    # Remove first case from live suite
    await service.remove_case_from_suite(suite.id, tc1.id)

    # Live suite now has cases [tc2, tc3]
    live_suite = await service.get_test_suite(suite.id)
    live_case_ids = [m.case_id for m in live_suite.case_memberships]
    assert live_case_ids == [tc2.id, tc3.id]

    # Verify snapshot still has cases [tc1, tc2]
    reloaded_snap = await service.get_snapshot(snap.id)
    assert reloaded_snap.case_count == 2
    snap_case_ids = [c["case_id"] for c in reloaded_snap.snapshot_content["cases"]]
    assert snap_case_ids == [tc1.id, tc2.id]


@pytest.mark.anyio
async def test_concurrent_snapshot_creations_sequential_versioning():
    """Verify concurrent snapshot creation requests for same suite produce distinct monotonic versions or clean failure."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        service = DatasetService(session)
        suite = await service.create_test_suite(TestSuiteCreate(name="Concurrent Suite"))
        tc1 = await service.create_test_case(TestCaseCreate(name="C1", input_variables={"a": 1}))
        tc2 = await service.create_test_case(TestCaseCreate(name="C2", input_variables={"a": 2}))
        await service.add_case_to_suite(suite.id, tc1.id)
        await service.add_case_to_suite(suite.id, tc2.id)
        suite_id = suite.id

    async def create_snap_task(idx: int):
        async with session_factory() as session:
            srv = DatasetService(session)
            return await srv.create_snapshot(
                suite_id=suite_id,
                metadata={"worker_idx": idx},
                fingerprint_version="V2",
            )

    results = await asyncio.gather(create_snap_task(1), create_snap_task(2), return_exceptions=True)

    successes = [r for r in results if not isinstance(r, Exception)]
    errors = [r for r in results if isinstance(r, Exception)]

    assert len(successes) >= 1
    if len(successes) == 2:
        versions = sorted([s.snapshot_version for s in successes])
        assert versions == [1, 2]
    else:
        assert successes[0].snapshot_version == 1
        assert any(
            isinstance(e, Exception)
            and ("UNIQUE constraint" in str(e) or "duplicate" in str(e).lower())
            for e in errors
        )

    await engine.dispose()


@pytest.mark.anyio
async def test_concurrent_race_case_update_vs_snapshot_creation():
    """Race condition test: Case update versus snapshot creation on SQLite.

    Verifies point-in-time consistency: the resulting snapshot is never torn.
    On SQLite, concurrent write operations either serialize cleanly or fail with OperationalError.
    Whichever snapshot succeeds captures a consistent state with valid fingerprint.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as s:
        srv = DatasetService(s)
        suite = await srv.create_test_suite(TestSuiteCreate(name="Race Case Suite"))
        tc = await srv.create_test_case(
            TestCaseCreate(name="Case Initial", input_variables={"value": "v1"})
        )
        await srv.add_case_to_suite(suite.id, tc.id)
        suite_id, case_id = suite.id, tc.id

    async def do_snapshot():
        async with session_factory() as s:
            return await DatasetService(s).create_snapshot(suite_id, fingerprint_version="V2")

    async def do_update():
        async with session_factory() as s:
            return await DatasetService(s).update_test_case(
                case_id, TestCaseUpdate(name="Case Updated", input_variables={"value": "v2"})
            )

    results = await asyncio.gather(do_snapshot(), do_update(), return_exceptions=True)
    successes = [r for r in results if not isinstance(r, Exception)]
    assert len(successes) >= 1

    snapshots = [r for r in successes if isinstance(r, SuiteSnapshot)]
    if snapshots:
        snap_res = snapshots[0]
        async with session_factory() as s:
            v_res = await DatasetService(s).verify_snapshot_fingerprint(snap_res.id)
            assert v_res.is_valid is True

        snap_case = snap_res.snapshot_content["cases"][0]
        if snap_case["name"] == "Case Initial":
            assert snap_case["input_variables"]["value"] == "v1"
        else:
            assert snap_case["name"] == "Case Updated"
            assert snap_case["input_variables"]["value"] == "v2"

    await engine.dispose()


@pytest.mark.anyio
async def test_concurrent_race_membership_addition_vs_snapshot_creation():
    """Race condition test: Membership addition versus snapshot creation on SQLite.

    Verifies that snapshot captures a coherent membership state (1 or 2 cases),
    with matching cryptographic verification.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as s:
        srv = DatasetService(s)
        suite = await srv.create_test_suite(TestSuiteCreate(name="Race Add Suite"))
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
    assert len(successes) >= 1

    snapshots = [r for r in successes if isinstance(r, SuiteSnapshot)]
    if snapshots:
        snap_res = snapshots[0]
        async with session_factory() as s:
            v_res = await DatasetService(s).verify_snapshot_fingerprint(snap_res.id)
            assert v_res.is_valid is True
        assert snap_res.case_count in (1, 2)
        assert len(snap_res.snapshot_content["cases"]) == snap_res.case_count

    await engine.dispose()


@pytest.mark.anyio
async def test_concurrent_race_membership_removal_vs_snapshot_creation():
    """Race condition test: Membership removal versus snapshot creation on SQLite.

    Verifies that snapshot captures either 2 cases or 1 case coherently, with valid cryptographic integrity.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as s:
        srv = DatasetService(s)
        suite = await srv.create_test_suite(TestSuiteCreate(name="Race Remove Suite"))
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
    assert len(successes) >= 1

    snapshots = [r for r in successes if isinstance(r, SuiteSnapshot)]
    if snapshots:
        snap_res = snapshots[0]
        async with session_factory() as s:
            v_res = await DatasetService(s).verify_snapshot_fingerprint(snap_res.id)
            assert v_res.is_valid is True
        assert snap_res.case_count in (1, 2)

    await engine.dispose()


@pytest.mark.anyio
async def test_concurrent_race_membership_reordering_vs_snapshot_creation():
    """Race condition test: Membership reordering versus snapshot creation on SQLite.

    Verifies that concurrent operations either serialize or fail cleanly without torn states.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as s:
        srv = DatasetService(s)
        suite = await srv.create_test_suite(TestSuiteCreate(name="Race Reorder Suite"))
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
    assert len(successes) >= 1

    snapshots = [r for r in successes if isinstance(r, SuiteSnapshot)]
    if snapshots:
        snap_res = snapshots[0]
        async with session_factory() as s:
            v_res = await DatasetService(s).verify_snapshot_fingerprint(snap_res.id)
            assert v_res.is_valid is True

        cases = snap_res.snapshot_content["cases"]
        assert len(cases) == 2

    await engine.dispose()
