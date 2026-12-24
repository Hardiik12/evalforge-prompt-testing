"""Dataset Service managing Test Cases, Test Suites, Membership, Validation, and Snapshots."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import (
    DatasetImportError,
    DuplicateSuiteMembershipError,
    EmptySuiteSnapshotError,
    PromptCompatibilityError,
    SuiteImmutabilityViolationError,
    SuiteSnapshotNotFoundError,
    TestCaseNotFoundError,
    TestCaseValidationError,
    TestSuiteNotFoundError,
)
from app.db.models.dataset import SuiteSnapshot, TestCase, TestSuite, TestSuiteCase
from app.db.models.prompt import PromptFamily, PromptVersion
from app.schemas.dataset import (
    DatasetExportResponse,
    DatasetImportRequest,
    DatasetImportResponse,
    ProvenanceManifest,
    SnapshotVerificationResult,
    SuiteValidationResult,
    TestCaseCreate,
    TestCaseUpdate,
    TestSuiteCreate,
    TestSuiteUpdate,
)
from app.schemas.prompt import VariableType
from app.services.dataset_fingerprint_service import (
    compute_container_metadata_hash,
    compute_dataset_fingerprint,
)
from app.services.secret_scanner import (
    scan_user_persisted_fields,
    scan_value_for_secrets,
    validate_no_secrets_in_fields,
)
from app.services.template_engine import _check_type

# Security limits for dataset import
MAX_IMPORT_PAYLOAD_SIZE = 10 * 1024 * 1024  # 10 MB
MAX_NESTING_DEPTH = 20


def check_nesting_depth(
    data: Any, current_depth: int = 1, max_depth: int = MAX_NESTING_DEPTH
) -> None:
    """Recursively ensure input structures do not exceed maximum permissible nesting depth."""
    if current_depth > max_depth:
        raise DatasetImportError(
            f"Dataset payload exceeds maximum allowed nesting depth of {max_depth} levels.",
            details={"max_depth": max_depth, "depth_reached": current_depth},
        )
    if isinstance(data, dict):
        for v in data.values():
            check_nesting_depth(v, current_depth + 1, max_depth)
    elif isinstance(data, list):
        for item in data:
            check_nesting_depth(item, current_depth + 1, max_depth)


def detect_secrets_in_structure(data: Any, path: str = "root") -> list[str]:
    """Backward-compatible helper to scan data structures for credentials and return label strings."""
    violations = scan_value_for_secrets(data, path)
    return [f"Detected {v.detector_label} at '{v.field_path}'" for v in violations]


def validate_test_case_secrets(input_variables: dict[str, Any]) -> None:
    """Backward-compatible helper enforcing zero secrets in test case input variables."""
    validate_no_secrets_in_fields("test_case", {"input_variables": input_variables})


class DatasetService:
    """Core domain service for Test Cases, Test Suites, Membership, and Snapshots."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # -------------------------------------------------------------------------
    # Test Cases
    # -------------------------------------------------------------------------

    async def create_test_case(self, payload: TestCaseCreate) -> TestCase:
        """Create a new evaluation test case after security and validation checks."""
        validate_no_secrets_in_fields(
            "test_case",
            {
                "name": payload.name,
                "description": payload.description,
                "input_variables": payload.input_variables,
                "expected_outcomes": payload.expected_outcomes,
                "tags": payload.tags,
                "category": payload.category,
                "metadata": payload.metadata,
            },
        )

        test_case = TestCase(
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description else None,
            input_variables=payload.input_variables,
            expected_outcomes=payload.expected_outcomes,
            tags=payload.tags,
            category=payload.category.strip() if payload.category else None,
            test_metadata=payload.metadata,
        )
        self.session.add(test_case)
        await self.session.commit()
        await self.session.refresh(test_case)
        return test_case

    async def get_test_case(self, case_id: str) -> TestCase:
        """Retrieve a test case by unique identifier."""
        stmt = select(TestCase).where(TestCase.id == case_id)
        result = await self.session.execute(stmt)
        case = result.scalar_one_or_none()
        if not case:
            raise TestCaseNotFoundError(
                f"Test case '{case_id}' was not found.",
                details={"case_id": case_id},
            )
        return case

    async def list_test_cases(
        self,
        limit: int = 50,
        offset: int = 0,
        tag: str | None = None,
        category: str | None = None,
    ) -> list[TestCase]:
        """List test cases with optional pagination and filtering."""
        stmt = select(TestCase).order_by(TestCase.created_at.desc()).offset(offset).limit(limit)
        if category:
            stmt = stmt.where(TestCase.category == category)
        result = await self.session.execute(stmt)
        cases = list(result.scalars().all())
        if tag:
            cases = [c for c in cases if tag in (c.tags or [])]
        return cases

    async def update_test_case(self, case_id: str, payload: TestCaseUpdate) -> TestCase:
        """Update fields of an existing test case."""
        case = await self.get_test_case(case_id)

        fields_to_check: dict[str, Any] = {}
        if payload.name is not None:
            fields_to_check["name"] = payload.name
        if payload.description is not None:
            fields_to_check["description"] = payload.description
        if payload.input_variables is not None:
            fields_to_check["input_variables"] = payload.input_variables
        if payload.expected_outcomes is not None:
            fields_to_check["expected_outcomes"] = payload.expected_outcomes
        if payload.tags is not None:
            fields_to_check["tags"] = payload.tags
        if payload.category is not None:
            fields_to_check["category"] = payload.category
        if payload.metadata is not None:
            fields_to_check["metadata"] = payload.metadata

        if fields_to_check:
            validate_no_secrets_in_fields("test_case", fields_to_check)

        if payload.name is not None:
            case.name = payload.name.strip()
        if payload.description is not None:
            case.description = payload.description.strip() if payload.description else None
        if payload.input_variables is not None:
            case.input_variables = payload.input_variables
        if payload.expected_outcomes is not None:
            case.expected_outcomes = payload.expected_outcomes
        if payload.tags is not None:
            case.tags = payload.tags
        if payload.category is not None:
            case.category = payload.category.strip() if payload.category else None
        if payload.metadata is not None:
            case.test_metadata = payload.metadata

        case.updated_at = datetime.now(UTC)
        await self.session.commit()
        await self.session.refresh(case)
        return case

    async def delete_test_case(self, case_id: str) -> None:
        """Delete a test case by ID."""
        case = await self.get_test_case(case_id)
        await self.session.delete(case)
        await self.session.commit()

    # -------------------------------------------------------------------------
    # Test Suites
    # -------------------------------------------------------------------------

    async def create_test_suite(self, payload: TestSuiteCreate) -> TestSuite:
        """Create a new test suite entity with optional prompt association."""
        validate_no_secrets_in_fields(
            "test_suite",
            {
                "name": payload.name,
                "description": payload.description,
                "tags": payload.tags,
            },
        )

        if payload.prompt_family_id:
            fam_stmt = select(PromptFamily).where(PromptFamily.id == payload.prompt_family_id)
            fam_res = await self.session.execute(fam_stmt)
            if not fam_res.scalar_one_or_none():
                raise PromptCompatibilityError(
                    f"Referenced prompt family '{payload.prompt_family_id}' does not exist.",
                    details={"prompt_family_id": payload.prompt_family_id},
                )

        if payload.prompt_version_id:
            ver_stmt = select(PromptVersion).where(PromptVersion.id == payload.prompt_version_id)
            ver_res = await self.session.execute(ver_stmt)
            ver = ver_res.scalar_one_or_none()
            if not ver:
                raise PromptCompatibilityError(
                    f"Referenced prompt version '{payload.prompt_version_id}' does not exist.",
                    details={"prompt_version_id": payload.prompt_version_id},
                )
            if payload.prompt_family_id and ver.prompt_family_id != payload.prompt_family_id:
                raise PromptCompatibilityError(
                    f"Prompt version '{payload.prompt_version_id}' belongs to family '{ver.prompt_family_id}', not '{payload.prompt_family_id}'.",
                    details={
                        "prompt_version_id": payload.prompt_version_id,
                        "prompt_family_id": payload.prompt_family_id,
                    },
                )

        suite = TestSuite(
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description else None,
            tags=payload.tags,
            prompt_family_id=payload.prompt_family_id,
            prompt_version_id=payload.prompt_version_id,
        )
        self.session.add(suite)
        await self.session.commit()
        await self.session.refresh(suite)
        return suite

    async def get_test_suite(self, suite_id: str) -> TestSuite:
        """Retrieve a test suite along with its ordered member test cases."""
        stmt = (
            select(TestSuite)
            .where(TestSuite.id == suite_id)
            .options(selectinload(TestSuite.case_memberships).selectinload(TestSuiteCase.test_case))
            .execution_options(populate_existing=True)
        )
        result = await self.session.execute(stmt)
        suite = result.scalar_one_or_none()
        if not suite:
            raise TestSuiteNotFoundError(
                f"Test suite '{suite_id}' was not found.",
                details={"suite_id": suite_id},
            )
        return suite

    async def list_test_suites(self, limit: int = 50, offset: int = 0) -> list[TestSuite]:
        """List test suites with pagination."""
        stmt = (
            select(TestSuite)
            .order_by(TestSuite.created_at.desc())
            .offset(offset)
            .limit(limit)
            .options(selectinload(TestSuite.case_memberships))
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def update_test_suite(self, suite_id: str, payload: TestSuiteUpdate) -> TestSuite:
        """Update test suite metadata or prompt associations."""
        suite = await self.get_test_suite(suite_id)

        fields_to_check: dict[str, Any] = {}
        if payload.name is not None:
            fields_to_check["name"] = payload.name
        if payload.description is not None:
            fields_to_check["description"] = payload.description
        if payload.tags is not None:
            fields_to_check["tags"] = payload.tags

        if fields_to_check:
            validate_no_secrets_in_fields("test_suite", fields_to_check)

        if payload.name is not None:
            suite.name = payload.name.strip()
        if payload.description is not None:
            suite.description = payload.description.strip() if payload.description else None
        if payload.tags is not None:
            suite.tags = payload.tags
        if payload.prompt_family_id is not None:
            suite.prompt_family_id = payload.prompt_family_id or None
        if payload.prompt_version_id is not None:
            suite.prompt_version_id = payload.prompt_version_id or None

        suite.updated_at = datetime.now(UTC)
        await self.session.commit()
        await self.session.refresh(suite)
        return suite

    async def delete_test_suite(self, suite_id: str) -> None:
        """Delete a test suite if it has no immutable snapshots."""
        suite = await self.get_test_suite(suite_id)

        snap_stmt = select(func.count(SuiteSnapshot.id)).where(SuiteSnapshot.suite_id == suite_id)
        snap_count = (await self.session.execute(snap_stmt)).scalar() or 0
        if snap_count > 0:
            raise SuiteImmutabilityViolationError(
                f"Cannot delete test suite '{suite_id}' because it has {snap_count} published immutable snapshot(s).",
                details={"suite_id": suite_id, "snapshot_count": snap_count},
            )

        await self.session.delete(suite)
        await self.session.commit()

    # -------------------------------------------------------------------------
    # Suite Membership & Ordering
    # -------------------------------------------------------------------------

    async def add_case_to_suite(
        self,
        suite_id: str,
        case_id: str,
        order_index: int | None = None,
    ) -> TestSuiteCase:
        """Add a test case to a test suite, ensuring unique membership and ordered sequence."""
        suite = await self.get_test_suite(suite_id)
        await self.get_test_case(case_id)

        dup_stmt = select(TestSuiteCase).where(
            TestSuiteCase.suite_id == suite_id,
            TestSuiteCase.case_id == case_id,
        )
        existing = (await self.session.execute(dup_stmt)).scalar_one_or_none()
        if existing:
            raise DuplicateSuiteMembershipError(
                f"Test case '{case_id}' already belongs to test suite '{suite_id}'.",
                details={"suite_id": suite_id, "case_id": case_id},
            )

        if order_index is None:
            max_order_stmt = select(func.max(TestSuiteCase.order_index)).where(
                TestSuiteCase.suite_id == suite_id
            )
            max_order = (await self.session.execute(max_order_stmt)).scalar()
            order_index = (max_order + 1) if max_order is not None else 0

        membership = TestSuiteCase(
            suite_id=suite.id,
            case_id=case_id,
            order_index=order_index,
        )
        self.session.add(membership)
        await self.session.commit()
        await self.session.refresh(membership)
        self.session.expire(suite, ["case_memberships"])

        await self.session.refresh(membership, ["test_case"])
        return membership

    async def remove_case_from_suite(self, suite_id: str, case_id: str) -> None:
        """Remove a test case from a test suite."""
        suite = await self.get_test_suite(suite_id)
        stmt = select(TestSuiteCase).where(
            TestSuiteCase.suite_id == suite_id,
            TestSuiteCase.case_id == case_id,
        )
        membership = (await self.session.execute(stmt)).scalar_one_or_none()
        if not membership:
            raise TestCaseNotFoundError(
                f"Test case '{case_id}' is not a member of test suite '{suite_id}'.",
                details={"suite_id": suite_id, "case_id": case_id},
            )

        await self.session.delete(membership)
        await self.session.commit()
        self.session.expire(suite, ["case_memberships"])

    async def reorder_suite_cases(self, suite_id: str, case_ids: list[str]) -> list[TestSuiteCase]:
        """Reorder member test cases in a suite according to the provided sequence."""
        suite = await self.get_test_suite(suite_id)
        current_members = {m.case_id: m for m in suite.case_memberships}

        if set(case_ids) != set(current_members.keys()):
            raise TestCaseValidationError(
                "The reordering list must contain all member test case IDs exactly once.",
                details={
                    "expected_cases": sorted(current_members.keys()),
                    "provided_cases": case_ids,
                },
            )

        for idx, cid in enumerate(case_ids):
            m = current_members[cid]
            m.order_index = idx

        await self.session.commit()
        self.session.expire(suite, ["case_memberships"])
        suite_reloaded = await self.get_test_suite(suite_id)
        return suite_reloaded.case_memberships

    # -------------------------------------------------------------------------
    # Validation & Prompt Compatibility
    # -------------------------------------------------------------------------

    async def validate_suite(self, suite_id: str) -> SuiteValidationResult:
        """Validate a suite's completeness, secrets, integrity, and prompt compatibility."""
        suite = await self.get_test_suite(suite_id)
        cases = [m.test_case for m in suite.case_memberships]

        errors: list[dict[str, Any]] = []
        warnings: list[dict[str, Any]] = []
        prompt_compat: dict[str, Any] | None = None

        if not cases:
            errors.append(
                {
                    "type": "EMPTY_SUITE",
                    "message": f"Test suite '{suite_id}' contains 0 test cases. A snapshot requires at least 1 case.",
                }
            )

        # Check suite secrets
        suite_violations = scan_user_persisted_fields(
            "test_suite",
            {
                "name": suite.name,
                "description": suite.description,
                "tags": suite.tags,
            },
        )
        if suite_violations:
            errors.append(
                {
                    "type": "SECRET_DETECTED",
                    "suite_id": suite.id,
                    "violations": [v.to_dict() for v in suite_violations],
                    "message": f"Test suite '{suite.name}' contains credentials or secrets.",
                }
            )

        # Scan each case
        for case in cases:
            case_violations = scan_user_persisted_fields(
                f"case[{case.id}]",
                {
                    "name": case.name,
                    "description": case.description,
                    "input_variables": case.input_variables,
                    "expected_outcomes": case.expected_outcomes,
                    "tags": case.tags,
                    "category": case.category,
                    "metadata": case.test_metadata,
                },
            )
            if case_violations:
                errors.append(
                    {
                        "type": "SECRET_DETECTED",
                        "case_id": case.id,
                        "case_name": case.name,
                        "violations": [v.to_dict() for v in case_violations],
                    }
                )

            if not case.expected_outcomes:
                warnings.append(
                    {
                        "type": "EMPTY_EXPECTED_OUTCOMES",
                        "case_id": case.id,
                        "case_name": case.name,
                        "message": f"Test case '{case.name}' has no expected outcomes defined.",
                    }
                )

        # Prompt Compatibility Check
        target_version: PromptVersion | None = None
        if suite.prompt_version_id:
            v_stmt = select(PromptVersion).where(PromptVersion.id == suite.prompt_version_id)
            target_version = (await self.session.execute(v_stmt)).scalar_one_or_none()
            if not target_version:
                errors.append(
                    {
                        "type": "INVALID_PROMPT_VERSION_REFERENCE",
                        "message": f"Associated prompt version '{suite.prompt_version_id}' does not exist.",
                    }
                )
        elif suite.prompt_family_id:
            pv_stmt = (
                select(PromptVersion)
                .where(
                    PromptVersion.prompt_family_id == suite.prompt_family_id,
                    PromptVersion.status == "PUBLISHED",
                )
                .order_by(PromptVersion.created_at.desc())
                .limit(1)
            )
            target_version = (await self.session.execute(pv_stmt)).scalar_one_or_none()

        if target_version:
            declared_vars = target_version.variable_definitions or []
            compat_errors: list[dict[str, Any]] = []
            declared_names = {vd["name"] for vd in declared_vars}

            for case in cases:
                supplied_vars = case.input_variables or {}

                # Check undeclared extra variables (returns WARNING, does not fail rendering or validation)
                extra_vars = set(supplied_vars.keys()) - declared_names
                if extra_vars:
                    warnings.append(
                        {
                            "type": "UNDECLARED_INPUT_VARIABLES",
                            "case_id": case.id,
                            "case_name": case.name,
                            "variables": sorted(extra_vars),
                            "message": (
                                f"Test case '{case.name}' supplies undeclared variable(s) "
                                f"{sorted(extra_vars)} which will be ignored during template rendering."
                            ),
                        }
                    )

                # Validate against variable contracts
                for vdef in declared_vars:
                    vname = vdef["name"]
                    vtype_raw = vdef.get("type", "string")
                    is_required = vdef.get("is_required", True)
                    default_val = vdef.get("default")

                    val = supplied_vars.get(vname)
                    if val is None:
                        if default_val is not None:
                            val = default_val
                        elif is_required:
                            compat_errors.append(
                                {
                                    "case_id": case.id,
                                    "case_name": case.name,
                                    "error": f"Missing required prompt variable: '{vname}'",
                                }
                            )
                            continue
                        else:
                            # Optional variable without default
                            val = ""

                    # Check type if value is not empty or if expected type is string
                    if val != "" or vtype_raw in (VariableType.STRING, "string"):
                        try:
                            vtype_enum = (
                                VariableType(vtype_raw) if isinstance(vtype_raw, str) else vtype_raw
                            )
                            _check_type(vname, val, vtype_enum)
                        except Exception as e:
                            compat_errors.append(
                                {
                                    "case_id": case.id,
                                    "case_name": case.name,
                                    "error": str(e),
                                }
                            )

            prompt_compat = {
                "prompt_version_id": target_version.id,
                "version_number": target_version.version_number,
                "prompt_fingerprint": target_version.prompt_fingerprint,
                "is_compatible": len(compat_errors) == 0,
                "issues": compat_errors,
            }
            if not prompt_compat["is_compatible"]:
                errors.append(
                    {
                        "type": "PROMPT_CONTRACT_MISMATCH",
                        "message": f"Suite cases fail prompt contract for version '{target_version.version_number}'.",
                        "details": compat_errors,
                    }
                )

        return SuiteValidationResult(
            suite_id=suite_id,
            is_valid=len(errors) == 0,
            case_count=len(cases),
            errors=errors,
            warnings=warnings,
            prompt_compatibility=prompt_compat,
        )

    # -------------------------------------------------------------------------
    # Immutable Suite Snapshots
    # -------------------------------------------------------------------------

    async def create_snapshot(
        self,
        suite_id: str,
        metadata: dict[str, Any] | None = None,
        fingerprint_version: str = "V1",
        created_by: str | None = None,
        parent_snapshot_id: str | None = None,
    ) -> SuiteSnapshot:
        """Create an immutable, versioned dataset snapshot from a test suite with row locking and provenance."""
        # Row-level lock on test_suites to serialize concurrent snapshot creation and guarantee point-in-time consistency
        stmt = (
            select(TestSuite)
            .where(TestSuite.id == suite_id)
            .options(selectinload(TestSuite.case_memberships).selectinload(TestSuiteCase.test_case))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        result = await self.session.execute(stmt)
        suite = result.scalar_one_or_none()
        if not suite:
            raise TestSuiteNotFoundError(
                f"Test suite '{suite_id}' was not found.",
                details={"suite_id": suite_id},
            )

        if not suite.case_memberships:
            raise EmptySuiteSnapshotError(
                f"Cannot create snapshot for test suite '{suite_id}': suite contains 0 test cases.",
                details={"suite_id": suite_id},
            )

        # Determine monotonic snapshot version
        ver_stmt = select(func.max(SuiteSnapshot.snapshot_version)).where(
            SuiteSnapshot.suite_id == suite_id
        )
        max_ver = (await self.session.execute(ver_stmt)).scalar()
        next_ver = (max_ver + 1) if max_ver is not None else 1

        # Freeze member cases preserving explicit order_index
        ordered_cases_data = []
        for membership in suite.case_memberships:
            c = membership.test_case
            ordered_cases_data.append(
                {
                    "case_id": c.id,
                    "name": c.name,
                    "description": c.description,
                    "input_variables": c.input_variables,
                    "expected_outcomes": c.expected_outcomes,
                    "tags": c.tags,
                    "category": c.category,
                    "metadata": c.test_metadata,
                }
            )

        # Calculate container metadata hash
        container_hash = compute_container_metadata_hash(
            suite_name=suite.name,
            suite_description=suite.description,
            tags=suite.tags,
            prompt_family_id=suite.prompt_family_id,
            prompt_version_id=suite.prompt_version_id,
        )

        # Calculate deterministic fingerprint (V1 or V2)
        v_clean = fingerprint_version.upper().removeprefix("DATASET_")
        fingerprint = compute_dataset_fingerprint(
            suite_name=suite.name,
            ordered_cases=ordered_cases_data,
            dataset_version=next_ver,
            version=v_clean,
        )

        # Frozen content
        content = {
            "suite_id": suite.id,
            "suite_name": suite.name,
            "suite_description": suite.description,
            "suite_tags": suite.tags,
            "prompt_family_id": suite.prompt_family_id,
            "prompt_version_id": suite.prompt_version_id,
            "snapshot_version": next_ver,
            "case_count": len(ordered_cases_data),
            "cases": ordered_cases_data,
        }

        # Parent snapshot resolution if any
        parent_ver = None
        if parent_snapshot_id:
            parent_stmt = select(SuiteSnapshot).where(SuiteSnapshot.id == parent_snapshot_id)
            parent_res = (await self.session.execute(parent_stmt)).scalar_one_or_none()
            if parent_res:
                parent_ver = parent_res.snapshot_version
        elif next_ver > 1:
            prev_stmt = select(SuiteSnapshot).where(
                SuiteSnapshot.suite_id == suite_id,
                SuiteSnapshot.snapshot_version == next_ver - 1,
            )
            prev_res = (await self.session.execute(prev_stmt)).scalar_one_or_none()
            if prev_res:
                parent_snapshot_id = prev_res.id
                parent_ver = prev_res.snapshot_version

        # Formal Provenance Manifest
        manifest = ProvenanceManifest(
            fingerprint_algorithm=f"DATASET_{v_clean}",
            content_fingerprint=fingerprint,
            container_metadata_hash=container_hash,
            source_suite_id=suite.id,
            source_suite_name=suite.name,
            snapshot_version=next_ver,
            case_count=len(ordered_cases_data),
            source_case_ids=[c["case_id"] for c in ordered_cases_data],
            created_at_utc=datetime.now(UTC).isoformat(),
            parent_snapshot_id=parent_snapshot_id,
            parent_snapshot_version=parent_ver,
            created_by=created_by,
            import_origin=(metadata.get("import_origin") if metadata else None),
        )

        prov = manifest.model_dump()
        if metadata:
            for k, v in metadata.items():
                if k not in prov:
                    prov[k] = v

        snapshot = SuiteSnapshot(
            suite_id=suite.id,
            snapshot_version=next_ver,
            snapshot_fingerprint=fingerprint,
            snapshot_content=content,
            case_count=len(ordered_cases_data),
            provenance_metadata=prov,
        )
        self.session.add(snapshot)
        await self.session.commit()
        await self.session.refresh(snapshot)
        return snapshot

    async def get_snapshot(self, snapshot_id: str) -> SuiteSnapshot:
        """Retrieve a specific historical suite snapshot by ID."""
        stmt = select(SuiteSnapshot).where(SuiteSnapshot.id == snapshot_id)
        result = await self.session.execute(stmt)
        snap = result.scalar_one_or_none()
        if not snap:
            raise SuiteSnapshotNotFoundError(
                f"Suite snapshot '{snapshot_id}' was not found.",
                details={"snapshot_id": snapshot_id},
            )
        return snap

    async def list_snapshots_for_suite(self, suite_id: str) -> list[SuiteSnapshot]:
        """List all snapshots generated for a given test suite."""
        await self.get_test_suite(suite_id)
        stmt = (
            select(SuiteSnapshot)
            .where(SuiteSnapshot.suite_id == suite_id)
            .order_by(SuiteSnapshot.snapshot_version.desc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_all_snapshots(self, limit: int = 50, offset: int = 0) -> list[SuiteSnapshot]:
        """List all snapshots across all suites, ordered by creation date descending."""
        stmt = (
            select(SuiteSnapshot)
            .order_by(SuiteSnapshot.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def verify_snapshot_fingerprint(self, snapshot_id: str) -> SnapshotVerificationResult:
        """Verify that the stored snapshot content matches its cryptographic fingerprint."""
        snapshot = await self.get_snapshot(snapshot_id)
        content = snapshot.snapshot_content
        suite_name = content.get("suite_name", "")
        cases = content.get("cases", [])
        version = snapshot.snapshot_version

        is_v2 = snapshot.snapshot_fingerprint.startswith("DATASET_V2:")
        algo_version = "V2" if is_v2 else "V1"

        recomputed = compute_dataset_fingerprint(
            suite_name=suite_name,
            ordered_cases=cases,
            dataset_version=version,
            version=algo_version,
        )

        # Check container metadata hash if present
        container_valid = True
        prov = snapshot.provenance_metadata or {}
        stored_container_hash = prov.get("container_metadata_hash")
        if stored_container_hash:
            computed_container_hash = compute_container_metadata_hash(
                suite_name=content.get("suite_name", ""),
                suite_description=content.get("suite_description"),
                tags=content.get("suite_tags"),
                prompt_family_id=content.get("prompt_family_id"),
                prompt_version_id=content.get("prompt_version_id"),
            )
            container_valid = stored_container_hash == computed_container_hash

        return SnapshotVerificationResult(
            snapshot_id=snapshot.id,
            is_valid=(recomputed == snapshot.snapshot_fingerprint),
            stored_fingerprint=snapshot.snapshot_fingerprint,
            computed_fingerprint=recomputed,
            case_count=snapshot.case_count,
            container_metadata_valid=container_valid,
        )

    # -------------------------------------------------------------------------
    # Export & Import
    # -------------------------------------------------------------------------

    async def export_suite(
        self,
        suite_id: str,
        format_version: str = "EVALFORGE_DATASET_V1",
    ) -> DatasetExportResponse:
        """Export a test suite and all member cases into a portable JSON package with secret scanning."""
        suite = await self.get_test_suite(suite_id)

        # Enforce zero-leakage secret-scanning policy on exported content
        validate_no_secrets_in_fields(
            "exported_suite",
            {
                "name": suite.name,
                "description": suite.description,
                "tags": suite.tags,
            },
        )

        cases_data = []
        for idx, m in enumerate(suite.case_memberships):
            c = m.test_case
            c_dict = {
                "name": c.name,
                "description": c.description,
                "input_variables": c.input_variables,
                "expected_outcomes": c.expected_outcomes,
                "tags": c.tags,
                "category": c.category,
                "metadata": c.test_metadata,
            }
            validate_no_secrets_in_fields(f"exported_case[{idx}]", c_dict)
            cases_data.append(c_dict)

        is_v2 = format_version.upper() == "EVALFORGE_DATASET_V2"
        algo_version = "V2" if is_v2 else "V1"
        fp = compute_dataset_fingerprint(
            suite_name=suite.name,
            ordered_cases=cases_data,
            dataset_version=1,
            version=algo_version,
        )

        return DatasetExportResponse(
            format_version=format_version,
            suite={
                "name": suite.name,
                "description": suite.description,
                "tags": suite.tags,
                "prompt_family_id": suite.prompt_family_id,
                "prompt_version_id": suite.prompt_version_id,
            },
            cases=cases_data,
            export_fingerprint=fp,
            content_fingerprint=fp if is_v2 else None,
            case_count=len(cases_data),
            exported_at_utc=datetime.now(UTC).isoformat(),
        )

    async def import_dataset(self, payload: DatasetImportRequest) -> DatasetImportResponse:
        """Import a dataset JSON package into a new or target test suite with strict security checks."""
        # 1. Payload size boundary check (10 MB limit)
        import json

        try:
            payload_size_bytes = len(json.dumps(payload.model_dump()).encode("utf-8"))
        except Exception:
            payload_size_bytes = 0
        if payload_size_bytes > MAX_IMPORT_PAYLOAD_SIZE:
            raise DatasetImportError(
                f"Dataset import payload exceeds maximum size limit of {MAX_IMPORT_PAYLOAD_SIZE} bytes (received {payload_size_bytes} bytes).",
                details={
                    "max_size_bytes": MAX_IMPORT_PAYLOAD_SIZE,
                    "received_size_bytes": payload_size_bytes,
                },
            )

        # 2. Format version validation
        supported_formats = {"EVALFORGE_DATASET_V1", "EVALFORGE_DATASET_V2"}
        if payload.format_version not in supported_formats:
            raise DatasetImportError(
                f"Unsupported dataset format version '{payload.format_version}'. Supported: {sorted(supported_formats)}",
                details={"provided_format": payload.format_version},
            )

        # 3. Max nesting depth check (20 levels)
        check_nesting_depth(payload.model_dump(), current_depth=1, max_depth=MAX_NESTING_DEPTH)

        # 4. Duplicate case check within payload (strict mode)
        if payload.strict:
            seen_names = set()
            seen_ids = set()
            for idx, c in enumerate(payload.cases):
                name = str(c.get("name", "")).strip()
                if not name:
                    raise DatasetImportError(
                        f"Case at index {idx} missing required 'name' field.",
                        details={"index": idx},
                    )
                if name in seen_names:
                    raise DatasetImportError(
                        f"Duplicate test case name '{name}' detected at index {idx} in import package.",
                        details={"duplicate_name": name, "index": idx},
                    )
                seen_names.add(name)

                cid = c.get("case_id") or c.get("id")
                if cid:
                    cid_str = str(cid).strip()
                    if cid_str in seen_ids:
                        raise DatasetImportError(
                            f"Duplicate test case identifier '{cid_str}' detected at index {idx} in import package.",
                            details={"duplicate_id": cid_str, "index": idx},
                        )
                    seen_ids.add(cid_str)

        # 5. Content tampering check (if expected_fingerprint provided)
        if payload.expected_fingerprint:
            is_exp_v2 = payload.expected_fingerprint.startswith("DATASET_V2:")
            algo = "V2" if is_exp_v2 else "V1"
            computed_fp = compute_dataset_fingerprint(
                suite_name=payload.suite_name or "",
                ordered_cases=payload.cases,
                dataset_version=1,
                version=algo,
            )
            if computed_fp != payload.expected_fingerprint:
                raise DatasetImportError(
                    f"Dataset payload tampering detected: expected fingerprint '{payload.expected_fingerprint}', but computed '{computed_fp}'.",
                    details={
                        "expected_fingerprint": payload.expected_fingerprint,
                        "computed_fingerprint": computed_fp,
                    },
                )

        # 6. Provenance manifest validation & tampering detection (if provided)
        if payload.provenance:
            prov = payload.provenance
            algo_raw = prov.get("fingerprint_algorithm")
            if not algo_raw:
                raise DatasetImportError(
                    "Malformed provenance manifest in import payload: missing 'fingerprint_algorithm'.",
                    details={"provenance": prov},
                )
            algo_norm = str(algo_raw).upper().removeprefix("DATASET_")
            if algo_norm not in ("V1", "V2"):
                raise DatasetImportError(
                    f"Unsupported provenance fingerprint algorithm '{algo_raw}'. Supported: 'DATASET_V1', 'DATASET_V2'.",
                    details={"algorithm": algo_raw},
                )

            prov_content_fp = prov.get("content_fingerprint")
            if not prov_content_fp:
                raise DatasetImportError(
                    "Malformed provenance manifest in import payload: missing 'content_fingerprint'.",
                    details={"provenance": prov},
                )

            computed_content_fp = compute_dataset_fingerprint(
                suite_name=payload.suite_name or "",
                ordered_cases=payload.cases,
                dataset_version=1,
                version=algo_norm,
            )
            if prov_content_fp != computed_content_fp:
                raise DatasetImportError(
                    f"Tampered provenance manifest detected: claimed content fingerprint '{prov_content_fp}' does not match computed '{computed_content_fp}'.",
                    details={
                        "claimed_fingerprint": prov_content_fp,
                        "computed_fingerprint": computed_content_fp,
                    },
                )

            prov_container_hash = prov.get("container_metadata_hash")
            if prov_container_hash and payload.suite_name:
                computed_container_hash = compute_container_metadata_hash(
                    suite_name=payload.suite_name,
                    suite_description=payload.suite_description,
                    tags=payload.tags,
                    prompt_family_id=payload.prompt_family_id,
                    prompt_version_id=payload.prompt_version_id,
                )
                if prov_container_hash != computed_container_hash:
                    raise DatasetImportError(
                        f"Tampered provenance manifest detected: container metadata hash '{prov_container_hash}' does not match computed '{computed_container_hash}'.",
                        details={
                            "claimed_hash": prov_container_hash,
                            "computed_hash": computed_container_hash,
                        },
                    )

        # 7. Check secrets across suite fields
        validate_no_secrets_in_fields(
            "import_suite",
            {
                "name": payload.suite_name,
                "description": payload.suite_description,
                "tags": payload.tags,
            },
        )

        # In strict mode: validate ALL cases for secrets up front
        if payload.strict:
            for idx, cdata in enumerate(payload.cases):
                validate_no_secrets_in_fields(
                    f"import_case[{idx}]",
                    {
                        "name": cdata.get("name"),
                        "description": cdata.get("description"),
                        "input_variables": cdata.get("input_variables"),
                        "expected_outcomes": cdata.get("expected_outcomes"),
                        "tags": cdata.get("tags"),
                        "category": cdata.get("category"),
                        "metadata": cdata.get("metadata"),
                    },
                )

        # 8. Execute import transaction
        try:
            if payload.suite_id:
                # Target existing suite (raises TestSuiteNotFoundError if non-existent)
                suite = await self.get_test_suite(payload.suite_id)
                if payload.strict:
                    existing_names = {
                        m.test_case.name for m in suite.case_memberships if m.test_case
                    }
                    existing_cids = {m.case_id for m in suite.case_memberships}
                    for idx, cdata in enumerate(payload.cases):
                        cname = str(cdata.get("name", "")).strip()
                        cid = cdata.get("case_id") or cdata.get("id")
                        if cname in existing_names:
                            raise DatasetImportError(
                                f"Test case '{cname}' at index {idx} is already a member of target suite '{suite.id}'.",
                                details={"suite_id": suite.id, "case_name": cname, "index": idx},
                            )
                        if cid and str(cid).strip() in existing_cids:
                            raise DatasetImportError(
                                f"Test case ID '{cid}' at index {idx} is already a member of target suite '{suite.id}'.",
                                details={"suite_id": suite.id, "case_id": cid, "index": idx},
                            )
            else:
                suite_name = (
                    payload.suite_name
                    or f"Imported Suite {datetime.now(UTC).strftime('%Y-%m-%d %H:%M')}"
                )
                suite = await self.create_test_suite(
                    TestSuiteCreate(
                        name=suite_name,
                        description=payload.suite_description or "Imported evaluation test suite",
                        tags=payload.tags,
                        prompt_family_id=payload.prompt_family_id,
                        prompt_version_id=payload.prompt_version_id,
                    )
                )

            imported_count = 0
            skipped_count = 0
            errors: list[str] = []
            created_cases_data = []

            for idx, cdata in enumerate(payload.cases):
                name = cdata.get("name")
                if not name:
                    if payload.strict:
                        raise DatasetImportError(
                            f"Case at index {idx} missing required 'name' field."
                        )
                    errors.append(f"Case at index {idx} missing required 'name' field; skipped.")
                    skipped_count += 1
                    continue

                try:
                    validate_no_secrets_in_fields(
                        f"import_case[{idx}]",
                        {
                            "name": name,
                            "description": cdata.get("description"),
                            "input_variables": cdata.get("input_variables"),
                            "expected_outcomes": cdata.get("expected_outcomes"),
                            "tags": cdata.get("tags"),
                            "category": cdata.get("category"),
                            "metadata": cdata.get("metadata"),
                        },
                    )

                    tc = await self.create_test_case(
                        TestCaseCreate(
                            name=name,
                            description=cdata.get("description"),
                            input_variables=cdata.get("input_variables") or {},
                            expected_outcomes=cdata.get("expected_outcomes") or {},
                            tags=cdata.get("tags") or [],
                            category=cdata.get("category"),
                            metadata=cdata.get("metadata") or {},
                        )
                    )
                    await self.add_case_to_suite(suite.id, tc.id, order_index=idx)
                    imported_count += 1
                    created_cases_data.append(
                        {
                            "name": tc.name,
                            "description": tc.description,
                            "input_variables": tc.input_variables,
                            "expected_outcomes": tc.expected_outcomes,
                            "tags": tc.tags,
                            "category": tc.category,
                            "metadata": tc.test_metadata,
                        }
                    )
                except Exception as e:
                    if payload.strict:
                        raise
                    errors.append(f"Case '{name}': {e}")
                    skipped_count += 1

            is_v2 = payload.format_version.upper() == "EVALFORGE_DATASET_V2"
            algo_version = "V2" if is_v2 else "V1"
            fingerprint = compute_dataset_fingerprint(
                suite_name=suite.name,
                ordered_cases=created_cases_data,
                dataset_version=1,
                version=algo_version,
            )

            return DatasetImportResponse(
                suite_id=suite.id,
                cases_imported=imported_count,
                cases_skipped=skipped_count,
                dataset_fingerprint=fingerprint,
                errors=errors,
            )
        except Exception:
            await self.session.rollback()
            raise
