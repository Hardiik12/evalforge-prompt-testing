"""Integration tests for Snapshot creation, content permanence, and database-level immutability."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    EmptySuiteSnapshotError,
    SuiteImmutabilityViolationError,
)
from app.schemas.dataset import TestCaseCreate, TestCaseUpdate, TestSuiteCreate
from app.services.dataset_service import DatasetService


@pytest.mark.anyio
async def test_snapshot_creation_and_permanence_on_case_edit(db_session: AsyncSession):
    """Verify that editing the original test case does NOT alter historic snapshot content."""
    service = DatasetService(db_session)

    # 1. Create suite and test case
    suite = await service.create_test_suite(TestSuiteCreate(name="Permanence Suite"))
    tc = await service.create_test_case(
        TestCaseCreate(
            name="Original Case",
            input_variables={"value": 100},
            expected_outcomes={"result": "valid"},
        )
    )
    await service.add_case_to_suite(suite.id, tc.id)

    # 2. Create Snapshot v1
    snap1 = await service.create_snapshot(suite.id, metadata={"run_tag": "baseline"})
    assert snap1.snapshot_version == 1
    assert snap1.case_count == 1
    assert snap1.snapshot_content["cases"][0]["input_variables"]["value"] == 100

    # 3. Edit original test case in database
    await service.update_test_case(tc.id, TestCaseUpdate(input_variables={"value": 999}))

    # 4. Fetch snapshot again; its frozen content must remain 100!
    reloaded_snap = await service.get_snapshot(snap1.id)
    assert reloaded_snap.snapshot_content["cases"][0]["input_variables"]["value"] == 100

    # 5. Verify cryptographic integrity remains valid
    verify_res = await service.verify_snapshot_fingerprint(snap1.id)
    assert verify_res.is_valid


@pytest.mark.anyio
async def test_empty_suite_snapshot_rejected(db_session: AsyncSession):
    """Verify creating a snapshot from an empty suite raises EmptySuiteSnapshotError."""
    service = DatasetService(db_session)
    suite = await service.create_test_suite(TestSuiteCreate(name="Empty Suite"))

    with pytest.raises(EmptySuiteSnapshotError):
        await service.create_snapshot(suite.id)


@pytest.mark.anyio
async def test_sequential_snapshot_versions(db_session: AsyncSession):
    """Verify multiple snapshots on the same suite increment snapshot_version monotonically."""
    service = DatasetService(db_session)
    suite = await service.create_test_suite(TestSuiteCreate(name="Multi Snap Suite"))
    tc = await service.create_test_case(TestCaseCreate(name="C1", input_variables={"k": "v"}))
    await service.add_case_to_suite(suite.id, tc.id)

    snap1 = await service.create_snapshot(suite.id)
    assert snap1.snapshot_version == 1

    snap2 = await service.create_snapshot(suite.id)
    assert snap2.snapshot_version == 2


@pytest.mark.anyio
async def test_raw_sql_update_rejected_by_trigger(db_session: AsyncSession):
    """Verify database-level trigger rejects direct raw SQL UPDATE on suite_snapshots."""
    service = DatasetService(db_session)
    suite = await service.create_test_suite(TestSuiteCreate(name="Trigger Suite"))
    tc = await service.create_test_case(TestCaseCreate(name="C", input_variables={"k": "v"}))
    await service.add_case_to_suite(suite.id, tc.id)
    snap = await service.create_snapshot(suite.id)

    # Attempt direct SQL UPDATE
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(
            text("UPDATE suite_snapshots SET snapshot_fingerprint = 'tampered' WHERE id = :id"),
            {"id": snap.id},
        )
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_raw_sql_delete_rejected_by_trigger(db_session: AsyncSession):
    """Verify database-level trigger rejects direct raw SQL DELETE on suite_snapshots."""
    service = DatasetService(db_session)
    suite = await service.create_test_suite(TestSuiteCreate(name="Del Trigger Suite"))
    tc = await service.create_test_case(TestCaseCreate(name="C", input_variables={"k": "v"}))
    await service.add_case_to_suite(suite.id, tc.id)
    snap = await service.create_snapshot(suite.id)

    # Attempt direct SQL DELETE
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(
            text("DELETE FROM suite_snapshots WHERE id = :id"),
            {"id": snap.id},
        )
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_suite_delete_with_snapshots_rejected(db_session: AsyncSession):
    """Verify deleting a test suite that has immutable snapshots is rejected at service and DB level."""
    service = DatasetService(db_session)
    suite = await service.create_test_suite(TestSuiteCreate(name="Suite With Snaps"))
    tc = await service.create_test_case(TestCaseCreate(name="C", input_variables={"k": "v"}))
    await service.add_case_to_suite(suite.id, tc.id)
    await service.create_snapshot(suite.id)

    # Service level check
    with pytest.raises(SuiteImmutabilityViolationError):
        await service.delete_test_suite(suite.id)

    # Direct raw SQL delete check
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(
            text("DELETE FROM test_suites WHERE id = :id"),
            {"id": suite.id},
        )
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)
