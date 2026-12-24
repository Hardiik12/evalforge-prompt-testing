"""Pydantic schemas for Test Cases, Test Suites, Membership, Snapshots, and Validation."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# -----------------------------------------------------------------------------
# Test Case Schemas
# -----------------------------------------------------------------------------


class TestCaseCreate(BaseModel):
    """Schema for creating a new evaluation test case."""

    __test__ = False

    name: str = Field(
        ..., min_length=1, max_length=255, description="Human-readable name of the test case"
    )
    description: str | None = Field(None, description="Optional description of the test scenario")
    input_variables: dict[str, Any] = Field(
        default_factory=dict, description="Input variables mapping to prompt template"
    )
    expected_outcomes: dict[str, Any] = Field(
        default_factory=dict, description="Expected assertion targets or evaluation criteria"
    )
    tags: list[str] = Field(default_factory=list, description="Categorization tags")
    category: str | None = Field(None, max_length=100, description="Functional or domain category")
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Structured arbitrary metadata"
    )


class TestCaseUpdate(BaseModel):
    """Schema for updating an existing test case."""

    __test__ = False

    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    input_variables: dict[str, Any] | None = None
    expected_outcomes: dict[str, Any] | None = None
    tags: list[str] | None = None
    category: str | None = None
    metadata: dict[str, Any] | None = None


class TestCaseResponse(BaseModel):
    """Schema for serialized test case response."""

    __test__ = False

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str | None
    input_variables: dict[str, Any]
    expected_outcomes: dict[str, Any]
    tags: list[str]
    category: str | None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


# -----------------------------------------------------------------------------
# Test Suite Schemas
# -----------------------------------------------------------------------------


class TestSuiteCreate(BaseModel):
    """Schema for creating a new test suite."""

    __test__ = False

    name: str = Field(..., min_length=1, max_length=255, description="Name of the test suite")
    description: str | None = Field(None, description="Optional description of suite objectives")
    tags: list[str] = Field(default_factory=list, description="Categorization tags")
    prompt_family_id: str | None = Field(None, description="Optional associated prompt family")
    prompt_version_id: str | None = Field(None, description="Optional associated prompt version")


class TestSuiteUpdate(BaseModel):
    """Schema for updating an existing test suite."""

    __test__ = False

    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    tags: list[str] | None = None
    prompt_family_id: str | None = None
    prompt_version_id: str | None = None


class TestSuiteResponse(BaseModel):
    """Schema for test suite response with aggregate count."""

    __test__ = False

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str | None
    tags: list[str]
    prompt_family_id: str | None
    prompt_version_id: str | None
    case_count: int = 0
    created_at: datetime
    updated_at: datetime


# -----------------------------------------------------------------------------
# Membership & Ordering Schemas
# -----------------------------------------------------------------------------


class SuiteCaseAddRequest(BaseModel):
    """Request to add a test case to a test suite."""

    case_id: str = Field(..., description="ID of the test case to add")
    order_index: int | None = Field(None, ge=0, description="Optional explicit sequence index")


class SuiteCaseReorderRequest(BaseModel):
    """Request to reorder test cases in a suite."""

    case_ids: list[str] = Field(
        ..., min_length=1, description="Complete list of case IDs in new sequence"
    )


class SuiteCaseItemResponse(BaseModel):
    """Ordered case item inside a test suite."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    case_id: str
    order_index: int
    added_at: datetime
    case: TestCaseResponse


# -----------------------------------------------------------------------------
# Snapshot & Provenance Schemas
# -----------------------------------------------------------------------------


class ProvenanceManifest(BaseModel):
    """Cryptographic provenance and lineage manifest for dataset snapshots."""

    model_config = ConfigDict(from_attributes=True)

    fingerprint_algorithm: str = "DATASET_V2"
    content_fingerprint: str
    container_metadata_hash: str
    source_suite_id: str
    source_suite_name: str
    snapshot_version: int
    case_count: int
    source_case_ids: list[str] = Field(default_factory=list)
    created_at_utc: str
    parent_snapshot_id: str | None = None
    parent_snapshot_version: int | None = None
    created_by: str | None = None
    import_origin: str | None = None


class SuiteSnapshotCreateRequest(BaseModel):
    """Request to generate an immutable suite snapshot."""

    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Provenance and experiment metadata"
    )
    fingerprint_version: str = Field(
        default="V1", description="Fingerprint version algorithm: 'V1' or 'V2'"
    )
    created_by: str | None = Field(None, description="Author or identity creating snapshot")
    parent_snapshot_id: str | None = Field(None, description="Lineage parent snapshot ID")


class SuiteSnapshotResponse(BaseModel):
    """Immutable suite snapshot response."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    suite_id: str
    snapshot_version: int
    snapshot_fingerprint: str
    case_count: int
    snapshot_content: dict[str, Any]
    provenance_metadata: dict[str, Any]
    created_at: datetime


class SnapshotVerificationResult(BaseModel):
    """Result of snapshot fingerprint integrity verification."""

    snapshot_id: str
    is_valid: bool
    stored_fingerprint: str
    computed_fingerprint: str
    case_count: int
    container_metadata_valid: bool = True


# -----------------------------------------------------------------------------
# Validation Schemas
# -----------------------------------------------------------------------------


class SuiteValidationResult(BaseModel):
    """Comprehensive validation result for a test suite."""

    suite_id: str
    is_valid: bool
    case_count: int
    errors: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    prompt_compatibility: dict[str, Any] | None = None


# -----------------------------------------------------------------------------
# Import / Export Schemas
# -----------------------------------------------------------------------------


class DatasetExportResponse(BaseModel):
    """Serialized dataset export envelope."""

    format_version: str = "EVALFORGE_DATASET_V1"
    suite: dict[str, Any]
    cases: list[dict[str, Any]]
    export_fingerprint: str
    content_fingerprint: str | None = None
    case_count: int
    exported_at_utc: str | None = None


class DatasetImportRequest(BaseModel):
    """Request envelope for importing a dataset."""

    format_version: str = Field(
        default="EVALFORGE_DATASET_V1", description="Dataset format version"
    )
    suite_id: str | None = Field(None, description="Optional target suite ID to import cases into")
    suite_name: str | None = None
    suite_description: str | None = None
    tags: list[str] = Field(default_factory=list)
    cases: list[dict[str, Any]] = Field(..., min_length=1)
    prompt_family_id: str | None = None
    prompt_version_id: str | None = None
    strict: bool = Field(
        default=False, description="When true, any validation failure rolls back the entire import"
    )
    expected_fingerprint: str | None = Field(
        None, description="Optional expected fingerprint to verify payload integrity"
    )
    import_origin: str | None = Field(None, description="Provenance origin tag")
    provenance: dict[str, Any] | None = Field(
        None, description="Optional provenance manifest to verify against payload"
    )


class DatasetImportResponse(BaseModel):
    """Result of dataset import operation."""

    suite_id: str
    cases_imported: int
    cases_skipped: int
    dataset_fingerprint: str
    errors: list[str] = Field(default_factory=list)
