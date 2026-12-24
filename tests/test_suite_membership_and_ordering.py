"""Unit and integration tests for Test Suite membership and deterministic ordering."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    DuplicateSuiteMembershipError,
    TestCaseNotFoundError,
    TestCaseValidationError,
)
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.services.dataset_service import DatasetService


@pytest.mark.anyio
async def test_suite_membership_addition_and_ordering(db_session: AsyncSession):
    """Verify test cases can be added with deterministic sequential ordering."""
    service = DatasetService(db_session)

    # 1. Create suite
    suite = await service.create_test_suite(TestSuiteCreate(name="Ordering Test Suite"))

    # 2. Create three test cases
    tc1 = await service.create_test_case(
        TestCaseCreate(name="Case Alpha", input_variables={"q": "A"})
    )
    tc2 = await service.create_test_case(
        TestCaseCreate(name="Case Beta", input_variables={"q": "B"})
    )
    tc3 = await service.create_test_case(
        TestCaseCreate(name="Case Gamma", input_variables={"q": "C"})
    )

    # 3. Add to suite in order
    m1 = await service.add_case_to_suite(suite.id, tc1.id)
    m2 = await service.add_case_to_suite(suite.id, tc2.id)
    m3 = await service.add_case_to_suite(suite.id, tc3.id)

    assert m1.order_index == 0
    assert m2.order_index == 1
    assert m3.order_index == 2

    # 4. Fetch suite and verify ordered retrieval
    suite_loaded = await service.get_test_suite(suite.id)
    assert len(suite_loaded.case_memberships) == 3
    assert [m.case_id for m in suite_loaded.case_memberships] == [tc1.id, tc2.id, tc3.id]


@pytest.mark.anyio
async def test_duplicate_suite_membership_rejected(db_session: AsyncSession):
    """Verify adding the same test case twice to a suite is strictly rejected."""
    service = DatasetService(db_session)

    suite = await service.create_test_suite(TestSuiteCreate(name="Dup Suite"))
    tc = await service.create_test_case(
        TestCaseCreate(name="Unique Case", input_variables={"x": 1})
    )

    await service.add_case_to_suite(suite.id, tc.id)

    with pytest.raises(DuplicateSuiteMembershipError):
        await service.add_case_to_suite(suite.id, tc.id)


@pytest.mark.anyio
async def test_suite_case_reordering(db_session: AsyncSession):
    """Verify member test cases can be reordered deterministically."""
    service = DatasetService(db_session)

    suite = await service.create_test_suite(TestSuiteCreate(name="Reorder Suite"))
    tc1 = await service.create_test_case(TestCaseCreate(name="Case 1", input_variables={"n": 1}))
    tc2 = await service.create_test_case(TestCaseCreate(name="Case 2", input_variables={"n": 2}))
    tc3 = await service.create_test_case(TestCaseCreate(name="Case 3", input_variables={"n": 3}))

    await service.add_case_to_suite(suite.id, tc1.id)
    await service.add_case_to_suite(suite.id, tc2.id)
    await service.add_case_to_suite(suite.id, tc3.id)

    # Reorder sequence to [tc3, tc1, tc2]
    reordered = await service.reorder_suite_cases(suite.id, [tc3.id, tc1.id, tc2.id])
    assert [m.case_id for m in reordered] == [tc3.id, tc1.id, tc2.id]
    assert [m.order_index for m in reordered] == [0, 1, 2]


@pytest.mark.anyio
async def test_reorder_invalid_case_list_rejected(db_session: AsyncSession):
    """Verify reordering with missing or extra case IDs is rejected."""
    service = DatasetService(db_session)

    suite = await service.create_test_suite(TestSuiteCreate(name="Invalid Reorder"))
    tc1 = await service.create_test_case(TestCaseCreate(name="Case 1", input_variables={"n": 1}))
    tc2 = await service.create_test_case(TestCaseCreate(name="Case 2", input_variables={"n": 2}))

    await service.add_case_to_suite(suite.id, tc1.id)
    await service.add_case_to_suite(suite.id, tc2.id)

    # Incomplete list
    with pytest.raises(TestCaseValidationError):
        await service.reorder_suite_cases(suite.id, [tc1.id])


@pytest.mark.anyio
async def test_remove_case_from_suite(db_session: AsyncSession):
    """Verify removing a test case from a suite succeeds."""
    service = DatasetService(db_session)

    suite = await service.create_test_suite(TestSuiteCreate(name="Removal Suite"))
    tc = await service.create_test_case(
        TestCaseCreate(name="Removable Case", input_variables={"n": 1})
    )

    await service.add_case_to_suite(suite.id, tc.id)
    await service.remove_case_from_suite(suite.id, tc.id)

    # Suite is now empty
    loaded = await service.get_test_suite(suite.id)
    assert len(loaded.case_memberships) == 0

    # Removing again raises error
    with pytest.raises(TestCaseNotFoundError):
        await service.remove_case_from_suite(suite.id, tc.id)
