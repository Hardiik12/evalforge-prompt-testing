"""Integration tests for the Dataset and Test Suite REST API."""

import pytest
from httpx import AsyncClient


@pytest.mark.anyio
async def test_test_case_crud_api(async_client: AsyncClient):
    """Verify test-case creation, retrieval, listing, patching, and deletion via API."""
    # 1. Create test case
    create_res = await async_client.post(
        "/api/v1/test-cases",
        json={
            "name": "API Math Test",
            "description": "Test addition",
            "input_variables": {"a": 10, "b": 20},
            "expected_outcomes": {"sum": 30},
            "tags": ["math", "core"],
            "category": "calculation",
            "metadata": {"complexity": "simple"},
        },
    )
    assert create_res.status_code == 201
    case_data = create_res.json()
    case_id = case_data["id"]
    assert case_id.startswith("tc_")
    assert case_data["name"] == "API Math Test"
    assert case_data["input_variables"]["a"] == 10

    # 2. Get test case
    get_res = await async_client.get(f"/api/v1/test-cases/{case_id}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == case_id

    # 3. List test cases
    list_res = await async_client.get("/api/v1/test-cases", params={"category": "calculation"})
    assert list_res.status_code == 200
    assert len(list_res.json()) >= 1

    # 4. Patch test case
    patch_res = await async_client.patch(
        f"/api/v1/test-cases/{case_id}",
        json={"name": "API Math Test Updated", "input_variables": {"a": 15, "b": 25}},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["name"] == "API Math Test Updated"
    assert patch_res.json()["input_variables"]["a"] == 15

    # 5. Delete test case
    del_res = await async_client.delete(f"/api/v1/test-cases/{case_id}")
    assert del_res.status_code == 204

    # 6. Verify 404 after deletion
    get_after_del = await async_client.get(f"/api/v1/test-cases/{case_id}")
    assert get_after_del.status_code == 404


@pytest.mark.anyio
async def test_test_case_secrets_rejection_api(async_client: AsyncClient):
    """Verify test-case creation with secrets returns 422 with RFC 7807 problem details."""
    res = await async_client.post(
        "/api/v1/test-cases",
        json={
            "name": "Secret Leak Test",
            "input_variables": {"api_key": "sk-1234567890abcdef1234567890"},
        },
    )
    assert res.status_code == 422
    err = res.json()
    assert err["error_code"] == "SECRET_DETECTED_IN_INPUT"


@pytest.mark.anyio
async def test_test_suite_and_snapshot_lifecycle_api(async_client: AsyncClient):
    """Verify full suite lifecycle: create suite, add cases, reorder, validate, snapshot, verify."""
    # 1. Create suite
    suite_res = await async_client.post(
        "/api/v1/test-suites",
        json={"name": "API Integration Suite", "description": "End-to-end suite"},
    )
    assert suite_res.status_code == 201
    suite_id = suite_res.json()["id"]

    # 2. Create two test cases
    c1_res = await async_client.post(
        "/api/v1/test-cases",
        json={"name": "Case One", "input_variables": {"x": 1}, "expected_outcomes": {"y": 2}},
    )
    c1_id = c1_res.json()["id"]

    c2_res = await async_client.post(
        "/api/v1/test-cases",
        json={"name": "Case Two", "input_variables": {"x": 2}, "expected_outcomes": {"y": 4}},
    )
    c2_id = c2_res.json()["id"]

    # 3. Add cases to suite
    add1_res = await async_client.post(
        f"/api/v1/test-suites/{suite_id}/cases",
        json={"case_id": c1_id},
    )
    assert add1_res.status_code == 201
    assert add1_res.json()["order_index"] == 0

    add2_res = await async_client.post(
        f"/api/v1/test-suites/{suite_id}/cases",
        json={"case_id": c2_id},
    )
    assert add2_res.status_code == 201
    assert add2_res.json()["order_index"] == 1

    # 4. Duplicate membership returns 409
    dup_res = await async_client.post(
        f"/api/v1/test-suites/{suite_id}/cases",
        json={"case_id": c1_id},
    )
    assert dup_res.status_code == 409
    assert dup_res.json()["error_code"] == "DUPLICATE_SUITE_MEMBERSHIP"

    # 5. Reorder cases
    reorder_res = await async_client.patch(
        f"/api/v1/test-suites/{suite_id}/cases/order",
        json={"case_ids": [c2_id, c1_id]},
    )
    assert reorder_res.status_code == 200
    members = reorder_res.json()
    assert members[0]["case_id"] == c2_id
    assert members[1]["case_id"] == c1_id

    # 6. Validate suite
    val_res = await async_client.post(f"/api/v1/test-suites/{suite_id}/validate")
    assert val_res.status_code == 200
    assert val_res.json()["is_valid"]
    assert val_res.json()["case_count"] == 2

    # 7. Create snapshot
    snap_res = await async_client.post(
        f"/api/v1/test-suites/{suite_id}/snapshots",
        json={"metadata": {"git_commit": "abc1234"}},
    )
    assert snap_res.status_code == 201
    snap_data = snap_res.json()
    snap_id = snap_data["id"]
    assert snap_id.startswith("snp_")
    assert snap_data["snapshot_version"] == 1
    assert snap_data["snapshot_fingerprint"].startswith("DATASET_V1:")
    assert snap_data["case_count"] == 2

    # 8. List snapshots for suite
    list_snaps = await async_client.get(f"/api/v1/test-suites/{suite_id}/snapshots")
    assert list_snaps.status_code == 200
    assert len(list_snaps.json()) == 1

    # 9. Get snapshot
    get_snap = await async_client.get(f"/api/v1/snapshots/{snap_id}")
    assert get_snap.status_code == 200
    assert get_snap.json()["id"] == snap_id

    # 10. Verify snapshot fingerprint
    verify_res = await async_client.post(f"/api/v1/snapshots/{snap_id}/verify")
    assert verify_res.status_code == 200
    assert verify_res.json()["is_valid"]
    assert verify_res.json()["stored_fingerprint"] == snap_data["snapshot_fingerprint"]
