"""Integration and unit tests for DATASET_V2 fingerprinting, Provenance Manifest, and container verification."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.services.dataset_fingerprint_service import (
    compute_container_metadata_hash,
    compute_dataset_fingerprint,
)
from app.services.dataset_service import DatasetService


def test_dataset_v1_vs_v2_suite_name_isolation():
    """Verify DATASET_V1 binds to suite name, while DATASET_V2 is pure evaluation content."""
    cases = [
        {
            "name": "Case 1",
            "input_variables": {"q": "apple"},
            "expected_outcomes": {"cat": "fruit"},
        },
        {
            "name": "Case 2",
            "input_variables": {"q": "spinach"},
            "expected_outcomes": {"cat": "veg"},
        },
    ]

    # In V1, different suite names produce DIFFERENT fingerprints
    fp1_v1 = compute_dataset_fingerprint("Suite Alpha", cases, dataset_version=1, version="V1")
    fp2_v1 = compute_dataset_fingerprint("Suite Beta", cases, dataset_version=1, version="V1")
    assert fp1_v1 != fp2_v1
    assert fp1_v1.startswith("DATASET_V1:")

    # In V2, different suite names produce IDENTICAL content fingerprints
    fp1_v2 = compute_dataset_fingerprint("Suite Alpha", cases, dataset_version=1, version="V2")
    fp2_v2 = compute_dataset_fingerprint("Suite Beta", cases, dataset_version=1, version="V2")
    assert fp1_v2 == fp2_v2
    assert fp1_v2.startswith("DATASET_V2:")


def test_dataset_v1_vs_v2_snapshot_version_isolation():
    """Verify DATASET_V1 binds to snapshot version number, while DATASET_V2 is version-invariant."""
    cases = [{"name": "Case 1", "input_variables": {"x": 10}, "expected_outcomes": {"y": 20}}]

    # In V1, different versions produce DIFFERENT fingerprints
    v1_ver1 = compute_dataset_fingerprint("Suite", cases, dataset_version=1, version="V1")
    v1_ver2 = compute_dataset_fingerprint("Suite", cases, dataset_version=2, version="V1")
    assert v1_ver1 != v1_ver2

    # In V2, different versions produce IDENTICAL content fingerprints
    v2_ver1 = compute_dataset_fingerprint("Suite", cases, dataset_version=1, version="V2")
    v2_ver2 = compute_dataset_fingerprint("Suite", cases, dataset_version=2, version="V2")
    assert v2_ver1 == v2_ver2


def test_dataset_v2_includes_case_metadata():
    """Verify DATASET_V2 considers evaluation metadata part of content, while V1 ignores it."""
    c_meta_a = [
        {
            "name": "C",
            "input_variables": {},
            "expected_outcomes": {},
            "metadata": {"difficulty": "hard"},
        }
    ]
    c_meta_b = [
        {
            "name": "C",
            "input_variables": {},
            "expected_outcomes": {},
            "metadata": {"difficulty": "easy"},
        }
    ]

    # V1 ignores metadata -> identical
    assert compute_dataset_fingerprint(
        "S", c_meta_a, 1, version="V1"
    ) == compute_dataset_fingerprint("S", c_meta_b, 1, version="V1")

    # V2 includes metadata -> distinct
    assert compute_dataset_fingerprint(
        "S", c_meta_a, 1, version="V2"
    ) != compute_dataset_fingerprint("S", c_meta_b, 1, version="V2")


def test_container_metadata_hash_determinism():
    """Verify deterministic hashing of container suite metadata."""
    h1 = compute_container_metadata_hash("Suite 1", "Description", ["tag1", "tag2"], "pf_1", "pv_1")
    h2 = compute_container_metadata_hash("Suite 1", "Description", ["tag2", "tag1"], "pf_1", "pv_1")
    assert h1 == h2
    assert len(h1) == 64


@pytest.mark.anyio
async def test_provenance_manifest_structure_and_lineage(db_session: AsyncSession):
    """Verify formal ProvenanceManifest fields, author tracking, and automated parent lineage."""
    service = DatasetService(db_session)

    suite = await service.create_test_suite(
        TestSuiteCreate(name="Lineage Suite", description="Testing lineage")
    )
    tc1 = await service.create_test_case(TestCaseCreate(name="Case 1", input_variables={"a": 1}))
    tc2 = await service.create_test_case(TestCaseCreate(name="Case 2", input_variables={"a": 2}))
    await service.add_case_to_suite(suite.id, tc1.id)
    await service.add_case_to_suite(suite.id, tc2.id)

    # 1. Snapshot 1 (V2 algorithm)
    snap1 = await service.create_snapshot(
        suite_id=suite.id,
        metadata={"import_origin": "synthetic_generator"},
        fingerprint_version="V2",
        created_by="eval_engineer@evalforge.ai",
    )

    prov1 = snap1.provenance_metadata
    assert prov1["fingerprint_algorithm"] == "DATASET_V2"
    assert prov1["content_fingerprint"] == snap1.snapshot_fingerprint
    assert prov1["source_suite_id"] == suite.id
    assert prov1["source_suite_name"] == "Lineage Suite"
    assert prov1["snapshot_version"] == 1
    assert prov1["case_count"] == 2
    assert prov1["created_by"] == "eval_engineer@evalforge.ai"
    assert prov1["import_origin"] == "synthetic_generator"
    assert prov1["parent_snapshot_id"] is None
    assert prov1["parent_snapshot_version"] is None
    assert "container_metadata_hash" in prov1

    # 2. Snapshot 2 (automatic parent resolution)
    tc3 = await service.create_test_case(TestCaseCreate(name="Case 3", input_variables={"a": 3}))
    await service.add_case_to_suite(suite.id, tc3.id)

    snap2 = await service.create_snapshot(
        suite_id=suite.id,
        fingerprint_version="V2",
        created_by="eval_lead@evalforge.ai",
    )

    prov2 = snap2.provenance_metadata
    assert prov2["snapshot_version"] == 2
    assert prov2["parent_snapshot_id"] == snap1.id
    assert prov2["parent_snapshot_version"] == 1
    assert prov2["case_count"] == 3


@pytest.mark.anyio
async def test_snapshot_verification_endpoint_v2(async_client: AsyncClient):
    """Verify /snapshots/{id}/verify endpoint validates DATASET_V2 snapshots and container metadata."""
    # 1. Create suite and cases
    suite_res = await async_client.post("/api/v1/test-suites", json={"name": "V2 Verify Suite"})
    suite_id = suite_res.json()["id"]

    c_res = await async_client.post(
        "/api/v1/test-cases", json={"name": "C1", "input_variables": {"v": 100}}
    )
    case_id = c_res.json()["id"]

    await async_client.post(f"/api/v1/test-suites/{suite_id}/cases", json={"case_id": case_id})

    # 2. Create snapshot specifying V2
    snap_res = await async_client.post(
        f"/api/v1/test-suites/{suite_id}/snapshots",
        json={"fingerprint_version": "V2", "created_by": "qa_team"},
    )
    assert snap_res.status_code == 201
    snap_id = snap_res.json()["id"]
    assert snap_res.json()["snapshot_fingerprint"].startswith("DATASET_V2:")

    # 3. Verify snapshot
    verify_res = await async_client.post(f"/api/v1/snapshots/{snap_id}/verify")
    assert verify_res.status_code == 200
    v_data = verify_res.json()
    assert v_data["is_valid"] is True
    assert v_data["container_metadata_valid"] is True
    assert v_data["stored_fingerprint"] == v_data["computed_fingerprint"]


@pytest.mark.anyio
async def test_dataset_v2_identical_content_across_suites_and_metadata(db_session: AsyncSession):
    """Verify DATASET_V2 produces bitwise identical fingerprints for identical case content regardless of suite metadata."""
    service = DatasetService(db_session)

    suite_alpha = await service.create_test_suite(
        TestSuiteCreate(
            name="Alpha Suite", description="Suite Alpha Description", tags=["alpha", "experiment"]
        )
    )
    suite_beta = await service.create_test_suite(
        TestSuiteCreate(
            name="Beta Suite",
            description="Suite Beta Different Description",
            tags=["beta", "production"],
        )
    )

    cases_def = [
        {
            "name": "TC 1",
            "input_variables": {"query": "hello"},
            "expected_outcomes": {"resp": "world"},
            "tags": ["greeting"],
            "category": "smoke",
        },
        {
            "name": "TC 2",
            "input_variables": {"query": "bye"},
            "expected_outcomes": {"resp": "farewell"},
            "tags": ["farewell"],
            "category": "regression",
        },
    ]

    for c in cases_def:
        tc_a = await service.create_test_case(TestCaseCreate(**c))
        tc_b = await service.create_test_case(TestCaseCreate(**c))
        await service.add_case_to_suite(suite_alpha.id, tc_a.id)
        await service.add_case_to_suite(suite_beta.id, tc_b.id)

    snap_alpha = await service.create_snapshot(
        suite_alpha.id, fingerprint_version="V2", created_by="author_a"
    )
    snap_beta = await service.create_snapshot(
        suite_beta.id, fingerprint_version="V2", created_by="author_b"
    )

    # Content fingerprints MUST be identical because evaluation payload is identical
    assert snap_alpha.snapshot_fingerprint == snap_beta.snapshot_fingerprint
    assert snap_alpha.snapshot_fingerprint.startswith("DATASET_V2:")

    # Container hashes MUST be different because container metadata (names/tags/descriptions) differs
    assert (
        snap_alpha.provenance_metadata["container_metadata_hash"]
        != snap_beta.provenance_metadata["container_metadata_hash"]
    )


def test_dataset_v2_content_sensitivity_matrix():
    """Verify sensitivity matrix of DATASET_V2 fingerprinting to all evaluation fields."""
    base_cases = [
        {
            "name": "Base Case 1",
            "description": "Base Desc",
            "input_variables": {"x": 10},
            "expected_outcomes": {"y": 20},
            "tags": ["unit"],
            "category": "math",
            "metadata": {"seed": 42},
        },
        {
            "name": "Base Case 2",
            "description": "Base Desc 2",
            "input_variables": {"x": 30},
            "expected_outcomes": {"y": 40},
            "tags": ["unit"],
            "category": "math",
            "metadata": {"seed": 43},
        },
    ]

    base_fp = compute_dataset_fingerprint("AnySuite", base_cases, version="V2")

    # 1. Changed input_variables
    changed_inputs = [dict(c) for c in base_cases]
    changed_inputs[0] = {**base_cases[0], "input_variables": {"x": 99}}
    assert compute_dataset_fingerprint("AnySuite", changed_inputs, version="V2") != base_fp

    # 2. Changed expected_outcomes
    changed_outcomes = [dict(c) for c in base_cases]
    changed_outcomes[0] = {**base_cases[0], "expected_outcomes": {"y": 99}}
    assert compute_dataset_fingerprint("AnySuite", changed_outcomes, version="V2") != base_fp

    # 3. Changed evaluation ordering (Case 2 before Case 1)
    reordered_cases = [base_cases[1], base_cases[0]]
    assert compute_dataset_fingerprint("AnySuite", reordered_cases, version="V2") != base_fp

    # 4. Changed tags
    changed_tags = [dict(c) for c in base_cases]
    changed_tags[0] = {**base_cases[0], "tags": ["integration"]}
    assert compute_dataset_fingerprint("AnySuite", changed_tags, version="V2") != base_fp

    # 5. Changed category
    changed_cat = [dict(c) for c in base_cases]
    changed_cat[0] = {**base_cases[0], "category": "physics"}
    assert compute_dataset_fingerprint("AnySuite", changed_cat, version="V2") != base_fp

    # 6. Changed metadata
    changed_meta = [dict(c) for c in base_cases]
    changed_meta[0] = {**base_cases[0], "metadata": {"seed": 999}}
    assert compute_dataset_fingerprint("AnySuite", changed_meta, version="V2") != base_fp


@pytest.mark.anyio
async def test_dataset_v2_tampered_fingerprint_and_container_verification(db_session: AsyncSession):
    """Verify verification service detects tampered content fingerprint and tampered container hash."""
    service = DatasetService(db_session)
    suite = await service.create_test_suite(TestSuiteCreate(name="Tamper Test Suite"))
    tc = await service.create_test_case(
        TestCaseCreate(name="TC Tamper", input_variables={"k": "v"})
    )
    await service.add_case_to_suite(suite.id, tc.id)

    snap = await service.create_snapshot(suite.id, fingerprint_version="V2")

    # Clean verification passes
    v_clean = await service.verify_snapshot_fingerprint(snap.id)
    assert v_clean.is_valid is True
    assert v_clean.container_metadata_valid is True

    # 1. Tamper content fingerprint on model instance directly in session
    snap.snapshot_fingerprint = (
        "DATASET_V2:0000000000000000000000000000000000000000000000000000000000000000"
    )
    v_tampered_fp = await service.verify_snapshot_fingerprint(snap.id)
    assert v_tampered_fp.is_valid is False
    assert v_tampered_fp.stored_fingerprint != v_tampered_fp.computed_fingerprint

    # 2. Tamper container metadata hash
    prov_tampered = dict(snap.provenance_metadata)
    prov_tampered["container_metadata_hash"] = "tampered_container_hash"
    snap.provenance_metadata = prov_tampered
    v_tampered_container = await service.verify_snapshot_fingerprint(snap.id)
    assert v_tampered_container.container_metadata_valid is False
