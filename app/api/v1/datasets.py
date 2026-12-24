"""API routes for Test Cases, Test Suites, Membership, Validation, and Snapshots."""

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.exceptions import DatasetImportError
from app.db.models.dataset import TestCase, TestSuite, TestSuiteCase
from app.schemas.dataset import (
    DatasetExportResponse,
    DatasetImportRequest,
    DatasetImportResponse,
    SnapshotVerificationResult,
    SuiteCaseAddRequest,
    SuiteCaseItemResponse,
    SuiteCaseReorderRequest,
    SuiteSnapshotCreateRequest,
    SuiteSnapshotResponse,
    SuiteValidationResult,
    TestCaseCreate,
    TestCaseResponse,
    TestCaseUpdate,
    TestSuiteCreate,
    TestSuiteResponse,
    TestSuiteUpdate,
)
from app.services.dataset_service import DatasetService

router = APIRouter(tags=["Datasets & Test Cases"])


def serialize_test_case(tc: TestCase) -> TestCaseResponse:
    """Helper to convert TestCase ORM instance to TestCaseResponse."""
    return TestCaseResponse(
        id=tc.id,
        name=tc.name,
        description=tc.description,
        input_variables=tc.input_variables,
        expected_outcomes=tc.expected_outcomes,
        tags=tc.tags,
        category=tc.category,
        metadata=tc.test_metadata,
        created_at=tc.created_at,
        updated_at=tc.updated_at,
    )


def serialize_test_suite(suite: TestSuite) -> TestSuiteResponse:
    """Helper to convert TestSuite ORM instance to TestSuiteResponse."""
    insp = inspect(suite)
    count = 0
    if "case_memberships" not in insp.unloaded and suite.case_memberships is not None:
        count = len(suite.case_memberships)
    return TestSuiteResponse(
        id=suite.id,
        name=suite.name,
        description=suite.description,
        tags=suite.tags,
        prompt_family_id=suite.prompt_family_id,
        prompt_version_id=suite.prompt_version_id,
        case_count=count,
        created_at=suite.created_at,
        updated_at=suite.updated_at,
    )


def serialize_suite_case_membership(membership: TestSuiteCase) -> SuiteCaseItemResponse:
    """Helper to convert TestSuiteCase ORM instance to SuiteCaseItemResponse."""
    return SuiteCaseItemResponse(
        id=membership.id,
        case_id=membership.case_id,
        order_index=membership.order_index,
        added_at=membership.added_at,
        case=serialize_test_case(membership.test_case),
    )


# -----------------------------------------------------------------------------
# Test Cases Endpoints
# -----------------------------------------------------------------------------


@router.post(
    "/test-cases",
    response_model=TestCaseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Test Case",
)
async def create_test_case(
    payload: TestCaseCreate,
    db: AsyncSession = Depends(get_db),
) -> TestCaseResponse:
    service = DatasetService(db)
    tc = await service.create_test_case(payload)
    return serialize_test_case(tc)


@router.get(
    "/test-cases",
    response_model=list[TestCaseResponse],
    summary="List Test Cases",
)
async def list_test_cases(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    tag: str | None = Query(default=None),
    category: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> list[TestCaseResponse]:
    service = DatasetService(db)
    cases = await service.list_test_cases(limit=limit, offset=offset, tag=tag, category=category)
    return [serialize_test_case(c) for c in cases]


@router.get(
    "/test-cases/{case_id}",
    response_model=TestCaseResponse,
    summary="Get Test Case",
)
async def get_test_case(
    case_id: str,
    db: AsyncSession = Depends(get_db),
) -> TestCaseResponse:
    service = DatasetService(db)
    tc = await service.get_test_case(case_id)
    return serialize_test_case(tc)


@router.patch(
    "/test-cases/{case_id}",
    response_model=TestCaseResponse,
    summary="Update Test Case",
)
async def update_test_case(
    case_id: str,
    payload: TestCaseUpdate,
    db: AsyncSession = Depends(get_db),
) -> TestCaseResponse:
    service = DatasetService(db)
    tc = await service.update_test_case(case_id, payload)
    return serialize_test_case(tc)


@router.delete(
    "/test-cases/{case_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete Test Case",
)
async def delete_test_case(
    case_id: str,
    db: AsyncSession = Depends(get_db),
) -> None:
    service = DatasetService(db)
    await service.delete_test_case(case_id)


# -----------------------------------------------------------------------------
# Test Suites Endpoints
# -----------------------------------------------------------------------------


@router.post(
    "/test-suites",
    response_model=TestSuiteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Test Suite",
)
async def create_test_suite(
    payload: TestSuiteCreate,
    db: AsyncSession = Depends(get_db),
) -> TestSuiteResponse:
    service = DatasetService(db)
    suite = await service.create_test_suite(payload)
    return serialize_test_suite(suite)


@router.get(
    "/test-suites",
    response_model=list[TestSuiteResponse],
    summary="List Test Suites",
)
async def list_test_suites(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[TestSuiteResponse]:
    service = DatasetService(db)
    suites = await service.list_test_suites(limit=limit, offset=offset)
    return [serialize_test_suite(s) for s in suites]


@router.get(
    "/test-suites/{suite_id}",
    response_model=TestSuiteResponse,
    summary="Get Test Suite",
)
async def get_test_suite(
    suite_id: str,
    db: AsyncSession = Depends(get_db),
) -> TestSuiteResponse:
    service = DatasetService(db)
    suite = await service.get_test_suite(suite_id)
    return serialize_test_suite(suite)


@router.patch(
    "/test-suites/{suite_id}",
    response_model=TestSuiteResponse,
    summary="Update Test Suite",
)
async def update_test_suite(
    suite_id: str,
    payload: TestSuiteUpdate,
    db: AsyncSession = Depends(get_db),
) -> TestSuiteResponse:
    service = DatasetService(db)
    suite = await service.update_test_suite(suite_id, payload)
    return serialize_test_suite(suite)


@router.delete(
    "/test-suites/{suite_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete Test Suite",
)
async def delete_test_suite(
    suite_id: str,
    db: AsyncSession = Depends(get_db),
) -> None:
    service = DatasetService(db)
    await service.delete_test_suite(suite_id)


# -----------------------------------------------------------------------------
# Suite Membership & Ordering Endpoints
# -----------------------------------------------------------------------------


@router.get(
    "/test-suites/{suite_id}/cases",
    response_model=list[SuiteCaseItemResponse],
    summary="List Test Cases in Suite",
)
async def list_suite_cases(
    suite_id: str,
    db: AsyncSession = Depends(get_db),
) -> list[SuiteCaseItemResponse]:
    service = DatasetService(db)
    suite = await service.get_test_suite(suite_id)
    sorted_members = sorted(suite.case_memberships or [], key=lambda m: m.order_index)
    return [serialize_suite_case_membership(m) for m in sorted_members]


@router.post(
    "/test-suites/{suite_id}/cases",
    response_model=SuiteCaseItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add Test Case to Suite",
)
async def add_case_to_suite(
    suite_id: str,
    payload: SuiteCaseAddRequest,
    db: AsyncSession = Depends(get_db),
) -> SuiteCaseItemResponse:
    service = DatasetService(db)
    membership = await service.add_case_to_suite(
        suite_id=suite_id,
        case_id=payload.case_id,
        order_index=payload.order_index,
    )
    return serialize_suite_case_membership(membership)


@router.delete(
    "/test-suites/{suite_id}/cases/{case_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove Test Case from Suite",
)
async def remove_case_from_suite(
    suite_id: str,
    case_id: str,
    db: AsyncSession = Depends(get_db),
) -> None:
    service = DatasetService(db)
    await service.remove_case_from_suite(suite_id=suite_id, case_id=case_id)


@router.patch(
    "/test-suites/{suite_id}/cases/order",
    response_model=list[SuiteCaseItemResponse],
    summary="Reorder Suite Cases",
)
async def reorder_suite_cases(
    suite_id: str,
    payload: SuiteCaseReorderRequest,
    db: AsyncSession = Depends(get_db),
) -> list[SuiteCaseItemResponse]:
    service = DatasetService(db)
    memberships = await service.reorder_suite_cases(suite_id=suite_id, case_ids=payload.case_ids)
    return [serialize_suite_case_membership(m) for m in memberships]


# -----------------------------------------------------------------------------
# Validation & Snapshot Endpoints
# -----------------------------------------------------------------------------


@router.post(
    "/test-suites/{suite_id}/validate",
    response_model=SuiteValidationResult,
    summary="Validate Test Suite",
)
async def validate_test_suite(
    suite_id: str,
    db: AsyncSession = Depends(get_db),
) -> SuiteValidationResult:
    service = DatasetService(db)
    return await service.validate_suite(suite_id)


@router.post(
    "/test-suites/{suite_id}/snapshots",
    response_model=SuiteSnapshotResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Suite Snapshot",
)
async def create_suite_snapshot(
    suite_id: str,
    payload: SuiteSnapshotCreateRequest,
    db: AsyncSession = Depends(get_db),
) -> SuiteSnapshotResponse:
    service = DatasetService(db)
    snapshot = await service.create_snapshot(
        suite_id,
        metadata=payload.metadata,
        fingerprint_version=payload.fingerprint_version,
        created_by=payload.created_by,
        parent_snapshot_id=payload.parent_snapshot_id,
    )
    return SuiteSnapshotResponse.model_validate(snapshot)


@router.get(
    "/test-suites/{suite_id}/snapshots",
    response_model=list[SuiteSnapshotResponse],
    summary="List Suite Snapshots",
)
async def list_suite_snapshots(
    suite_id: str,
    db: AsyncSession = Depends(get_db),
) -> list[SuiteSnapshotResponse]:
    service = DatasetService(db)
    snapshots = await service.list_snapshots_for_suite(suite_id)
    return [SuiteSnapshotResponse.model_validate(s) for s in snapshots]


@router.get(
    "/snapshots",
    response_model=list[SuiteSnapshotResponse],
    summary="List all snapshots across all suites",
)
async def list_all_snapshots(
    suite_id: str | None = Query(None, description="Optional suite ID filter"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[SuiteSnapshotResponse]:
    service = DatasetService(db)
    if suite_id:
        snapshots = await service.list_snapshots_for_suite(suite_id)
    else:
        snapshots = await service.list_all_snapshots(limit=limit, offset=offset)
    return [SuiteSnapshotResponse.model_validate(s) for s in snapshots]


@router.get(
    "/snapshots/{snapshot_id}",
    response_model=SuiteSnapshotResponse,
    summary="Get Historical Snapshot",
)
async def get_snapshot(
    snapshot_id: str,
    db: AsyncSession = Depends(get_db),
) -> SuiteSnapshotResponse:
    service = DatasetService(db)
    snapshot = await service.get_snapshot(snapshot_id)
    return SuiteSnapshotResponse.model_validate(snapshot)


@router.post(
    "/snapshots/{snapshot_id}/verify",
    response_model=SnapshotVerificationResult,
    summary="Verify Snapshot Fingerprint",
)
async def verify_snapshot(
    snapshot_id: str,
    db: AsyncSession = Depends(get_db),
) -> SnapshotVerificationResult:
    service = DatasetService(db)
    return await service.verify_snapshot_fingerprint(snapshot_id)


# -----------------------------------------------------------------------------
# Import / Export Endpoints
# -----------------------------------------------------------------------------


@router.get(
    "/test-suites/{suite_id}/export",
    response_model=DatasetExportResponse,
    summary="Export Test Suite",
)
async def export_suite(
    suite_id: str,
    format_version: str = Query(
        "EVALFORGE_DATASET_V1",
        description="Format version: EVALFORGE_DATASET_V1 or EVALFORGE_DATASET_V2",
    ),
    db: AsyncSession = Depends(get_db),
) -> DatasetExportResponse:
    service = DatasetService(db)
    return await service.export_suite(suite_id, format_version=format_version)


@router.post(
    "/test-suites/import",
    response_model=DatasetImportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Import Dataset",
)
async def import_dataset(
    payload: DatasetImportRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> DatasetImportResponse:
    from app.services.dataset_service import MAX_IMPORT_PAYLOAD_SIZE

    content_length = request.headers.get("content-length")
    if content_length and int(content_length) > MAX_IMPORT_PAYLOAD_SIZE:
        raise DatasetImportError(
            f"Dataset import payload exceeds maximum size limit of {MAX_IMPORT_PAYLOAD_SIZE} bytes (received {content_length} bytes).",
            details={
                "max_size_bytes": MAX_IMPORT_PAYLOAD_SIZE,
                "received_size_bytes": int(content_length),
            },
        )
    service = DatasetService(db)
    return await service.import_dataset(payload)
