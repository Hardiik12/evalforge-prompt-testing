"""Adversarial security and integrity tests for dataset import and export."""

import json

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatasetImportError, SecretDetectedError, TestSuiteNotFoundError
from app.db.models.dataset import TestCase, TestSuite
from app.schemas.dataset import DatasetImportRequest, TestCaseCreate, TestSuiteCreate
from app.services.dataset_fingerprint_service import (
    compute_dataset_fingerprint,
)
from app.services.dataset_service import DatasetService


@pytest.mark.anyio
async def test_import_rejects_malformed_json_via_api(async_client: AsyncClient):
    """1. Verify malformed JSON payload sent to import API returns HTTP 422 SCHEMA_VALIDATION_ERROR."""
    res = await async_client.post(
        "/api/v1/test-suites/import",
        content=b'{"suite_name": "Broken Suite", "cases": [ { name: invalid_json }',
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 422
    err_json = res.json()
    assert err_json["error_code"] == "SCHEMA_VALIDATION_ERROR"


@pytest.mark.anyio
async def test_import_rejects_invalid_utf8_via_api(async_client: AsyncClient):
    """2. Verify non-UTF-8 bytes sent to import API are rejected."""
    bad_bytes = b'{"suite_name": "Bad UTF-8 \xff\xfe", "cases": [{"name": "C1"}]}'
    res = await async_client.post(
        "/api/v1/test-suites/import",
        content=bad_bytes,
        headers={"Content-Type": "application/json"},
    )
    # FastAPI/Starlette rejects non-decodable bodies with 400 or 422
    assert res.status_code in (400, 422)


@pytest.mark.anyio
async def test_import_rejects_payload_exceeding_10mb(db_session: AsyncSession):
    """3. Verify importing payloads exceeding 10 MB limit is rejected with DatasetImportError."""
    service = DatasetService(db_session)
    # Large payload with string exceeding 10 MB
    large_string = "x" * (10 * 1024 * 1024 + 1024)
    payload = DatasetImportRequest(
        suite_name="Oversized Suite",
        cases=[{"name": "Big Case", "input_variables": {"blob": large_string}}],
    )
    with pytest.raises(DatasetImportError) as exc_info:
        await service.import_dataset(payload)

    assert "exceeds maximum size limit" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_import_rejects_excessive_nesting_depth(db_session: AsyncSession):
    """4. Verify recursive nesting deeper than 20 levels is rejected to protect against stack exhaustion."""
    service = DatasetService(db_session)

    nested_dict: dict = {"base": "val"}
    for i in range(25):
        nested_dict = {f"level_{i}": nested_dict}

    payload = DatasetImportRequest(
        suite_name="Deep Nesting Suite",
        cases=[
            {
                "name": "Nested Case",
                "input_variables": {"deep": nested_dict},
            }
        ],
    )

    with pytest.raises(DatasetImportError) as exc_info:
        await service.import_dataset(payload)

    assert "nesting depth" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_import_strict_mode_rejects_duplicate_case_names(db_session: AsyncSession):
    """5a. Verify strict mode rejects import packages containing duplicate test case names."""
    service = DatasetService(db_session)
    payload = DatasetImportRequest(
        suite_name="Duplicate Names Suite",
        strict=True,
        cases=[
            {"name": "Duplicate Case Alpha", "input_variables": {"v": 1}},
            {"name": "Unique Case Beta", "input_variables": {"v": 2}},
            {"name": "Duplicate Case Alpha", "input_variables": {"v": 3}},
        ],
    )

    with pytest.raises(DatasetImportError) as exc_info:
        await service.import_dataset(payload)

    assert "duplicate test case name" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_import_strict_mode_rejects_duplicate_case_ids(db_session: AsyncSession):
    """5b. Verify strict mode rejects import packages containing duplicate explicit case identifiers."""
    service = DatasetService(db_session)
    payload = DatasetImportRequest(
        suite_name="Duplicate IDs Suite",
        strict=True,
        cases=[
            {"name": "Case One", "case_id": "tc_fixed_01", "input_variables": {"v": 1}},
            {"name": "Case Two", "case_id": "tc_fixed_01", "input_variables": {"v": 2}},
        ],
    )

    with pytest.raises(DatasetImportError) as exc_info:
        await service.import_dataset(payload)

    assert "duplicate test case identifier" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_import_duplicate_suite_membership_rejected(db_session: AsyncSession):
    """6. Verify importing duplicate cases into an existing suite triggers membership rejection in strict mode."""
    service = DatasetService(db_session)
    suite = await service.create_test_suite(TestSuiteCreate(name="Existing Target Suite"))
    tc = await service.create_test_case(TestCaseCreate(name="Pre-existing Case"))
    await service.add_case_to_suite(suite.id, tc.id)

    # Attempt importing a case with duplicate name in strict mode
    payload = DatasetImportRequest(
        suite_id=suite.id,
        strict=True,
        cases=[{"name": "Pre-existing Case", "input_variables": {"v": 1}}],
    )
    # The duplicate case name is flagged
    with pytest.raises(DatasetImportError) as exc_info:
        await service.import_dataset(payload)
    assert "already a member" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_import_rejects_unsupported_format_version(db_session: AsyncSession):
    """7. Verify payloads with unknown or unsupported format versions are rejected."""
    service = DatasetService(db_session)
    payload = DatasetImportRequest(
        format_version="UNKNOWN_FORMAT_V99",
        suite_name="Bad Format Suite",
        cases=[{"name": "Valid Case"}],
    )

    with pytest.raises(DatasetImportError) as exc_info:
        await service.import_dataset(payload)

    assert "unsupported dataset format" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_import_conflicting_suite_identifier_raises_not_found(db_session: AsyncSession):
    """8. Verify specifying a non-existent target suite ID raises TestSuiteNotFoundError."""
    service = DatasetService(db_session)
    payload = DatasetImportRequest(
        suite_id="ts_nonexistent_9999",
        cases=[{"name": "Valid Case"}],
    )
    with pytest.raises(TestSuiteNotFoundError) as exc_info:
        await service.import_dataset(payload)

    assert "ts_nonexistent_9999" in str(exc_info.value)


@pytest.mark.anyio
async def test_import_rejects_embedded_secrets_in_any_field(db_session: AsyncSession):
    """9. Verify embedded secrets in suite description or case fields are rejected."""
    service = DatasetService(db_session)
    secret = "sk-ant-api03-abcdef1234567890abcdef1234567890-abcdef"

    # Secret in suite description
    payload1 = DatasetImportRequest(
        suite_name="Infected Suite",
        suite_description=f"Leaking: {secret}",
        cases=[{"name": "Clean Case"}],
    )
    with pytest.raises(SecretDetectedError):
        await service.import_dataset(payload1)

    # Secret in case expected_outcomes
    payload2 = DatasetImportRequest(
        suite_name="Infected Case Suite",
        strict=True,
        cases=[
            {
                "name": "Case with Secret Outcome",
                "expected_outcomes": {"auth": secret},
            }
        ],
    )
    with pytest.raises(SecretDetectedError):
        await service.import_dataset(payload2)


@pytest.mark.anyio
async def test_import_detects_tampered_expected_fingerprint(db_session: AsyncSession):
    """10. Verify mismatch between expected_fingerprint and payload contents is rejected."""
    service = DatasetService(db_session)
    cases = [{"name": "Case A", "input_variables": {"x": 10}}]

    fake_tampered_fp = "DATASET_V2:0000000000000000000000000000000000000000000000000000000000000000"
    payload = DatasetImportRequest(
        suite_name="Tampered Suite",
        format_version="EVALFORGE_DATASET_V2",
        cases=cases,
        expected_fingerprint=fake_tampered_fp,
    )

    with pytest.raises(DatasetImportError) as exc_info:
        await service.import_dataset(payload)

    assert "tampering detected" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_import_detects_tampered_provenance_manifest(db_session: AsyncSession):
    """11. Verify tampered provenance manifest in import payload is rejected."""
    service = DatasetService(db_session)
    cases = [{"name": "Case Verified", "input_variables": {"x": 1}}]

    # Provenance claiming wrong content fingerprint
    payload = DatasetImportRequest(
        suite_name="Provenance Tamper Suite",
        format_version="EVALFORGE_DATASET_V2",
        cases=cases,
        provenance={
            "fingerprint_algorithm": "DATASET_V2",
            "content_fingerprint": "DATASET_V2:fakefakefakefakefakefakefakefakefakefakefakefakefakefakefakefake",
        },
    )

    with pytest.raises(DatasetImportError) as exc_info:
        await service.import_dataset(payload)

    assert "tampered provenance manifest" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_import_strict_mode_transactional_rollback(db_session: AsyncSession):
    """12. Verify transactional atomicity: if case 5 fails in strict mode, cases 1-4 and the suite are completely rolled back."""
    service = DatasetService(db_session)

    initial_suites_count = (
        await db_session.execute(select(func.count(TestSuite.id)))
    ).scalar() or 0
    initial_cases_count = (await db_session.execute(select(func.count(TestCase.id)))).scalar() or 0

    secret = "ghp_1234567890abcdef1234567890abcdef123456"
    payload = DatasetImportRequest(
        suite_name="Rollback Suite",
        strict=True,
        cases=[
            {"name": "Valid Case 1", "input_variables": {"v": 1}},
            {"name": "Valid Case 2", "input_variables": {"v": 2}},
            {"name": "Valid Case 3", "input_variables": {"v": 3}},
            {"name": "Valid Case 4", "input_variables": {"v": 4}},
            {"name": "Invalid Case 5", "input_variables": {"token": secret}},
        ],
    )

    with pytest.raises(SecretDetectedError):
        await service.import_dataset(payload)

    final_suites_count = (await db_session.execute(select(func.count(TestSuite.id)))).scalar() or 0
    final_cases_count = (await db_session.execute(select(func.count(TestCase.id)))).scalar() or 0

    assert final_suites_count == initial_suites_count, (
        "Suite was not rolled back upon import failure!"
    )
    assert final_cases_count == initial_cases_count, (
        "Orphaned test cases were persisted after rollback!"
    )


@pytest.mark.anyio
async def test_duplicate_import_attempts_consistency(db_session: AsyncSession):
    """13. Verify importing identical payload twice as new suites creates two distinct suites with identical V2 fingerprints."""
    service = DatasetService(db_session)
    cases = [
        {"name": "Case Repeat 1", "input_variables": {"x": 10}},
        {"name": "Case Repeat 2", "input_variables": {"x": 20}},
    ]
    payload1 = DatasetImportRequest(
        suite_name="Import Attempt 1", format_version="EVALFORGE_DATASET_V2", cases=cases
    )
    payload2 = DatasetImportRequest(
        suite_name="Import Attempt 2", format_version="EVALFORGE_DATASET_V2", cases=cases
    )

    res1 = await service.import_dataset(payload1)
    res2 = await service.import_dataset(payload2)

    assert res1.suite_id != res2.suite_id, "Each import should create its own distinct suite"
    assert res1.dataset_fingerprint == res2.dataset_fingerprint, (
        "Identical content must have identical V2 fingerprint"
    )


@pytest.mark.anyio
async def test_deterministic_exports_from_identical_logical_content(db_session: AsyncSession):
    """14. Verify exporting two separate suites containing identical cases produces deterministic identical fingerprints."""
    service = DatasetService(db_session)

    s1 = await service.create_test_suite(TestSuiteCreate(name="Logical Suite 1"))
    s2 = await service.create_test_suite(TestSuiteCreate(name="Logical Suite 2"))

    c1 = await service.create_test_case(TestCaseCreate(name="Shared A", input_variables={"q": 1}))
    c2 = await service.create_test_case(TestCaseCreate(name="Shared B", input_variables={"q": 2}))

    await service.add_case_to_suite(s1.id, c1.id, order_index=0)
    await service.add_case_to_suite(s1.id, c2.id, order_index=1)
    await service.add_case_to_suite(s2.id, c1.id, order_index=0)
    await service.add_case_to_suite(s2.id, c2.id, order_index=1)

    exp1 = await service.export_suite(s1.id, format_version="EVALFORGE_DATASET_V2")
    exp2 = await service.export_suite(s2.id, format_version="EVALFORGE_DATASET_V2")

    assert exp1.export_fingerprint == exp2.export_fingerprint
    assert exp1.content_fingerprint == exp2.content_fingerprint
    assert exp1.cases == exp2.cases


@pytest.mark.anyio
async def test_import_rejection_of_unsupported_or_malformed_provenance(db_session: AsyncSession):
    """15. Verify malformed provenance missing algorithm or with unsupported algorithm is rejected."""
    service = DatasetService(db_session)
    cases = [{"name": "Case A"}]

    # Missing fingerprint_algorithm
    p_bad1 = DatasetImportRequest(
        suite_name="Malformed Prov 1",
        cases=cases,
        provenance={"content_fingerprint": "DATASET_V2:abc"},
    )
    with pytest.raises(DatasetImportError) as exc1:
        await service.import_dataset(p_bad1)
    assert "missing 'fingerprint_algorithm'" in str(exc1.value).lower()

    # Unsupported fingerprint_algorithm
    p_bad2 = DatasetImportRequest(
        suite_name="Malformed Prov 2",
        cases=cases,
        provenance={
            "fingerprint_algorithm": "DATASET_V99",
            "content_fingerprint": "DATASET_V99:abc",
        },
    )
    with pytest.raises(DatasetImportError) as exc2:
        await service.import_dataset(p_bad2)
    assert "unsupported provenance fingerprint algorithm" in str(exc2.value).lower()


@pytest.mark.anyio
async def test_export_scans_and_rejects_embedded_secrets(db_session: AsyncSession):
    """16. Verify export_suite enforces secret scanning policy and rejects export if secret is embedded."""
    service = DatasetService(db_session)
    suite = await service.create_test_suite(TestSuiteCreate(name="Clean Suite"))
    tc = await service.create_test_case(
        TestCaseCreate(name="Clean Case", input_variables={"k": "v"})
    )
    await service.add_case_to_suite(suite.id, tc.id)

    # Directly inject secret into database model to simulate compromised / un-scanned historical data
    secret = "sk-1234567890abcdef1234567890abcdef1234567890"
    tc.test_metadata = {"injected_secret": secret}
    await db_session.commit()

    with pytest.raises(SecretDetectedError) as exc_info:
        await service.export_suite(suite.id)

    assert "secret" in str(exc_info.value).lower()
    assert secret not in str(exc_info.value)  # Zero secret leakage!


@pytest.mark.anyio
async def test_export_security_no_internal_db_ids_leaked(async_client: AsyncClient):
    """Verify exported dataset contains only portable fields and does not leak database UUIDs."""
    suite_res = await async_client.post(
        "/api/v1/test-suites", json={"name": "Export Security Suite"}
    )
    suite_id = suite_res.json()["id"]

    c_res = await async_client.post(
        "/api/v1/test-cases",
        json={
            "name": "Portable Case",
            "input_variables": {"k": "v"},
            "metadata": {"tag": "portable"},
        },
    )
    case_id = c_res.json()["id"]
    await async_client.post(f"/api/v1/test-suites/{suite_id}/cases", json={"case_id": case_id})

    exp_res = await async_client.get(
        f"/api/v1/test-suites/{suite_id}/export?format_version=EVALFORGE_DATASET_V2"
    )
    assert exp_res.status_code == 200
    exp_data = exp_res.json()

    for c in exp_data["cases"]:
        assert "id" not in c
        assert "created_at" not in c
        assert "updated_at" not in c
        assert case_id not in json.dumps(c)

    computed_fp = compute_dataset_fingerprint(
        suite_name="Export Security Suite",
        ordered_cases=exp_data["cases"],
        version="V2",
    )
    assert exp_data["export_fingerprint"] == computed_fp
