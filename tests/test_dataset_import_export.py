"""Integration tests for Dataset JSON Export and Import capabilities."""

import pytest
from httpx import AsyncClient


@pytest.mark.anyio
async def test_dataset_export_and_import_cycle(async_client: AsyncClient):
    """Verify roundtrip export and import preserves content and cryptographic fingerprint."""
    # 1. Create suite and test cases
    suite_res = await async_client.post(
        "/api/v1/test-suites",
        json={"name": "Source Export Suite", "tags": ["export", "benchmark"]},
    )
    suite_id = suite_res.json()["id"]

    c1 = (
        await async_client.post(
            "/api/v1/test-cases",
            json={
                "name": "Case A",
                "input_variables": {"query": "apple"},
                "expected_outcomes": {"cat": "fruit"},
            },
        )
    ).json()

    c2 = (
        await async_client.post(
            "/api/v1/test-cases",
            json={
                "name": "Case B",
                "input_variables": {"query": "carrot"},
                "expected_outcomes": {"cat": "vegetable"},
            },
        )
    ).json()

    await async_client.post(f"/api/v1/test-suites/{suite_id}/cases", json={"case_id": c1["id"]})
    await async_client.post(f"/api/v1/test-suites/{suite_id}/cases", json={"case_id": c2["id"]})

    # 2. Export suite
    export_res = await async_client.get(f"/api/v1/test-suites/{suite_id}/export")
    assert export_res.status_code == 200
    export_data = export_res.json()
    assert export_data["format_version"] == "EVALFORGE_DATASET_V1"
    assert export_data["case_count"] == 2
    orig_fp = export_data["export_fingerprint"]
    assert orig_fp.startswith("DATASET_V1:")

    # 3. Import dataset as a new suite
    import_res = await async_client.post(
        "/api/v1/test-suites/import",
        json={
            "suite_name": "Source Export Suite",
            "suite_description": "Imported copy",
            "tags": ["export", "benchmark"],
            "cases": export_data["cases"],
        },
    )
    assert import_res.status_code == 201
    import_data = import_res.json()
    assert import_data["cases_imported"] == 2
    assert import_data["cases_skipped"] == 0
    assert import_data["dataset_fingerprint"] == orig_fp

    # 4. Export the imported suite; verify fingerprint matches origin exactly
    new_suite_id = import_data["suite_id"]
    new_export = (await async_client.get(f"/api/v1/test-suites/{new_suite_id}/export")).json()
    assert new_export["export_fingerprint"] == orig_fp


@pytest.mark.anyio
async def test_dataset_import_partial_failure_reporting(async_client: AsyncClient):
    """Verify malformed cases in import payload are skipped and reported without breaking import."""
    import_res = await async_client.post(
        "/api/v1/test-suites/import",
        json={
            "suite_name": "Mixed Quality Suite",
            "cases": [
                {"name": "Valid Case", "input_variables": {"k": "v"}},
                {"name": "", "input_variables": {}},  # Empty name -> invalid
                {
                    "name": "Secret Leak",
                    "input_variables": {"token": "sk-1234567890abcdef1234567890"},
                },  # Secret -> invalid
            ],
        },
    )
    assert import_res.status_code == 201
    data = import_res.json()
    assert data["cases_imported"] == 1
    assert data["cases_skipped"] == 2
    assert len(data["errors"]) == 2
