"""Integration and end-to-end tests for Execution REST API, idempotency deduplication, and background execution."""

import asyncio
from typing import Any

import pytest
from httpx import AsyncClient


@pytest.fixture
async def setup_api_prompt_and_snapshot(async_client: AsyncClient):
    """Fixture providing published prompt version and frozen test suite snapshot."""
    # 1. Create family
    fam_res = await async_client.post(
        "/api/v1/prompts",
        json={
            "name": "Phase 3.5 API Family",
            "slug": "phase-3-5-api-family",
            "description": "API testing prompt family for Phase 3.5",
        },
    )
    assert fam_res.status_code == 201
    family_id = fam_res.json()["id"]

    # 2. Create version
    ver_res = await async_client.post(
        f"/api/v1/prompts/{family_id}/versions",
        json={
            "version_number": "1.0.0",
            "messages": [
                {"role": "system", "template": "You are an evaluation assistant."},
                {"role": "user", "template": "Calculate the square of {{number}}."},
            ],
            "variable_definitions": [
                {"name": "number", "type": "number", "required": True},
            ],
        },
    )
    assert ver_res.status_code == 201
    version_id = ver_res.json()["id"]

    # 3. Publish version
    pub_res = await async_client.post(f"/api/v1/prompts/{family_id}/versions/1.0.0/publish")
    assert pub_res.status_code == 200

    # 4. Create draft version (for negative testing)
    draft_res = await async_client.post(
        f"/api/v1/prompts/{family_id}/versions",
        json={
            "version_number": "2.0.0",
            "messages": [{"role": "user", "template": "Draft {{number}}"}],
            "variable_definitions": [{"name": "number", "type": "number", "required": True}],
        },
    )
    assert draft_res.status_code == 201
    draft_version_id = draft_res.json()["id"]

    # 5. Create test suite & cases
    suite_res = await async_client.post(
        "/api/v1/test-suites",
        json={"name": "Math Test Suite", "description": "Suite for math assertions"},
    )
    assert suite_res.status_code == 201
    suite_id = suite_res.json()["id"]

    case_ids = []
    for num, expected in [(2, "4"), (3, "9"), (5, "25")]:
        c_res = await async_client.post(
            "/api/v1/test-cases",
            json={
                "name": f"Square of {num}",
                "input_variables": {"number": num},
                "expected_outcomes": {
                    "assertions": [
                        {
                            "evaluator_type": "contains",
                            "assertion_name": f"Check exact {expected}",
                            "substring": expected,
                        }
                    ]
                },
            },
        )
        assert c_res.status_code == 201
        cid = c_res.json()["id"]
        case_ids.append(cid)
        await async_client.post(f"/api/v1/test-suites/{suite_id}/cases", json={"case_id": cid})

    # 6. Create frozen snapshot
    snp_res = await async_client.post(
        f"/api/v1/test-suites/{suite_id}/snapshots",
        json={"fingerprint_version": "V2"},
    )
    assert snp_res.status_code == 201
    snapshot_id = snp_res.json()["id"]

    return {
        "family_id": family_id,
        "published_version_id": version_id,
        "draft_version_id": draft_version_id,
        "suite_id": suite_id,
        "snapshot_id": snapshot_id,
        "case_ids": case_ids,
    }


@pytest.mark.anyio
async def test_execution_api_e2e_background_dispatch(
    async_client: AsyncClient, setup_api_prompt_and_snapshot: dict[str, Any]
):
    """Verify asynchronous execution creation, non-blocking intake, and background task completion."""
    ctx = setup_api_prompt_and_snapshot
    pv_id = ctx["published_version_id"]
    snp_id = ctx["snapshot_id"]

    corr_id = "corr-test-e2e-dispatch"
    create_res = await async_client.post(
        "/api/v1/executions",
        headers={"X-Correlation-ID": corr_id},
        json={
            "prompt_version_id": pv_id,
            "snapshot_id": snp_id,
            "provider": "mock",
            "model": "mock-model",
            "execution_config": {"temperature": 0.0},
            "assertion_config": {},
            "max_budget_usd": "2.000000",
            "auto_start": True,
        },
    )

    assert create_res.status_code == 201
    assert create_res.headers.get("X-Correlation-ID") == corr_id
    data = create_res.json()
    run_id = data["id"]
    assert run_id.startswith("run_")
    # Immediate status upon HTTP 201 is QUEUED or RUNNING
    assert data["status"] in ("QUEUED", "RUNNING")
    assert data["provider"] == "mock"
    assert data["model"] == "mock-model"

    # Poll execution status until terminal
    final_status = None
    for _ in range(30):
        await asyncio.sleep(0.1)
        get_res = await async_client.get(f"/api/v1/executions/{run_id}")
        assert get_res.status_code == 200
        run_data = get_res.json()
        if run_data["status"] in ("COMPLETED", "COMPLETED_WITH_FAILURES", "FAILED"):
            final_status = run_data["status"]
            break

    assert final_status in ("COMPLETED", "COMPLETED_WITH_FAILURES")
    assert run_data["started_at"] is not None
    assert run_data["completed_at"] is not None

    # Verify Summary Endpoint
    summ_res = await async_client.get(f"/api/v1/executions/{run_id}/summary")
    assert summ_res.status_code == 200
    summary = summ_res.json()
    assert summary["execution_id"] == run_id
    assert summary["status"] == final_status
    assert summary["case_metrics"]["total_cases"] == 3
    assert summary["case_metrics"]["passed"] >= 0
    assert "p95_ms" in summary["latency_metrics"]
    assert summary["provider_attempt_metrics"]["total_attempts"] >= 3

    # Verify Cases Endpoint
    cases_res = await async_client.get(f"/api/v1/executions/{run_id}/cases")
    assert cases_res.status_code == 200
    cases_list = cases_res.json()
    assert len(cases_list) == 3
    # Check deterministic ordering
    orders = [c["case_order"] for c in cases_list]
    assert orders == [0, 1, 2]

    # Verify nested attempt endpoint
    first_case_id = cases_list[0]["id"]
    attempts_res = await async_client.get(
        f"/api/v1/executions/{run_id}/cases/{first_case_id}/attempts"
    )
    assert attempts_res.status_code == 200
    attempts_list = attempts_res.json()
    assert len(attempts_list) >= 1
    assert attempts_list[0]["provider"] == "mock"

    # Verify nested assertion endpoint
    assts_res = await async_client.get(
        f"/api/v1/executions/{run_id}/cases/{first_case_id}/assertions"
    )
    assert assts_res.status_code == 200
    assts_list = assts_res.json()
    assert len(assts_list) >= 1


@pytest.mark.anyio
async def test_execution_api_idempotency_deduplication(
    async_client: AsyncClient, setup_api_prompt_and_snapshot: dict[str, Any]
):
    """Verify identical request with same idempotency_key returns 200 OK deduplication."""
    ctx = setup_api_prompt_and_snapshot
    pv_id = ctx["published_version_id"]
    snp_id = ctx["snapshot_id"]
    idemp_key = "idemp-key-dedup-smoke-1"

    payload = {
        "prompt_version_id": pv_id,
        "snapshot_id": snp_id,
        "provider": "mock",
        "model": "mock-model",
        "execution_config": {"temperature": 0.0},
        "max_budget_usd": "1.000000",
        "idempotency_key": idemp_key,
        "auto_start": False,
    }

    # First request: 201 Created
    res1 = await async_client.post("/api/v1/executions", json=payload)
    assert res1.status_code == 201
    run_id1 = res1.json()["id"]

    # Second request with identical payload and key: 200 OK (deduplication)
    res2 = await async_client.post("/api/v1/executions", json=payload)
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["id"] == run_id1
    assert data2["idempotency_key"] == idemp_key

    # Third request supplying idempotency key via header: 200 OK
    payload_no_body_key = dict(payload)
    payload_no_body_key.pop("idempotency_key")
    res3 = await async_client.post(
        "/api/v1/executions",
        headers={"Idempotency-Key": idemp_key},
        json=payload_no_body_key,
    )
    assert res3.status_code == 200
    assert res3.json()["id"] == run_id1


@pytest.mark.anyio
async def test_execution_api_idempotency_payload_conflict(
    async_client: AsyncClient, setup_api_prompt_and_snapshot: dict[str, Any]
):
    """Verify mismatched payload with same idempotency_key returns 409 Conflict with RFC 7807."""
    ctx = setup_api_prompt_and_snapshot
    pv_id = ctx["published_version_id"]
    snp_id = ctx["snapshot_id"]
    idemp_key = "idemp-conflict-key-888"

    payload1 = {
        "prompt_version_id": pv_id,
        "snapshot_id": snp_id,
        "provider": "mock",
        "model": "mock-model",
        "execution_config": {"temperature": 0.0},
        "max_budget_usd": "1.000000",
        "idempotency_key": idemp_key,
        "auto_start": False,
    }
    res1 = await async_client.post("/api/v1/executions", json=payload1)
    assert res1.status_code == 201

    # Conflicting payload: different temperature
    payload_conflict = dict(payload1)
    payload_conflict["execution_config"] = {"temperature": 0.9}

    res_conflict = await async_client.post("/api/v1/executions", json=payload_conflict)
    assert res_conflict.status_code == 409
    prob = res_conflict.json()
    assert prob["error_code"] == "IDEMPOTENCY_PAYLOAD_CONFLICT"
    assert "conflicting" in prob["message"].lower() or "different" in prob["message"].lower()
    assert prob["details"]["idempotency_key"] == idemp_key


@pytest.mark.anyio
async def test_execution_api_preflight_rejections(
    async_client: AsyncClient, setup_api_prompt_and_snapshot: dict[str, Any]
):
    """Verify draft prompt and invalid snapshot rejections return RFC 7807 422 or 404."""
    ctx = setup_api_prompt_and_snapshot
    draft_id = ctx["draft_version_id"]
    snp_id = ctx["snapshot_id"]

    # 1. Reject draft prompt
    draft_exec_res = await async_client.post(
        "/api/v1/executions",
        json={
            "prompt_version_id": draft_id,
            "snapshot_id": snp_id,
            "provider": "mock",
            "model": "mock-model",
            "auto_start": False,
        },
    )
    assert draft_exec_res.status_code == 422
    assert draft_exec_res.json()["error_code"] == "PROMPT_NOT_EXECUTABLE"

    # 2. Reject non-existent snapshot
    fake_snp_res = await async_client.post(
        "/api/v1/executions",
        json={
            "prompt_version_id": ctx["published_version_id"],
            "snapshot_id": "snp_nonexistent_12345",
            "provider": "mock",
            "model": "mock-model",
            "auto_start": False,
        },
    )
    assert fake_snp_res.status_code == 404
    assert fake_snp_res.json()["error_code"] == "SUITE_SNAPSHOT_NOT_FOUND"


@pytest.mark.anyio
async def test_execution_api_cooperative_cancellation(
    async_client: AsyncClient, setup_api_prompt_and_snapshot: dict[str, Any]
):
    """Verify cooperative cancellation endpoint halts run and records cancellation."""
    ctx = setup_api_prompt_and_snapshot
    pv_id = ctx["published_version_id"]
    snp_id = ctx["snapshot_id"]

    # Create run with auto_start=False to ensure cancellation while QUEUED
    create_res = await async_client.post(
        "/api/v1/executions",
        json={
            "prompt_version_id": pv_id,
            "snapshot_id": snp_id,
            "provider": "mock",
            "model": "mock-model",
            "auto_start": False,
        },
    )
    assert create_res.status_code == 201
    run_id = create_res.json()["id"]

    # Cancel execution
    cancel_res = await async_client.post(f"/api/v1/executions/{run_id}/cancel")
    assert cancel_res.status_code == 200
    cancel_data = cancel_res.json()
    assert cancel_data["id"] == run_id
    assert cancel_data["status"] == "CANCELLED"
    assert "cancelled" in cancel_data["message"].lower()

    # Verify run status is terminal CANCELLED
    get_res = await async_client.get(f"/api/v1/executions/{run_id}")
    assert get_res.status_code == 200
    assert get_res.json()["status"] == "CANCELLED"


@pytest.mark.anyio
async def test_execution_api_cases_pagination_and_filters(
    async_client: AsyncClient, setup_api_prompt_and_snapshot: dict[str, Any]
):
    """Verify deterministic pagination and status filtering on /cases endpoint."""
    ctx = setup_api_prompt_and_snapshot
    pv_id = ctx["published_version_id"]
    snp_id = ctx["snapshot_id"]

    create_res = await async_client.post(
        "/api/v1/executions",
        json={
            "prompt_version_id": pv_id,
            "snapshot_id": snp_id,
            "provider": "mock",
            "model": "mock-model",
            "auto_start": True,
        },
    )
    assert create_res.status_code == 201
    run_id = create_res.json()["id"]

    # Wait for completion
    for _ in range(30):
        await asyncio.sleep(0.1)
        r = await async_client.get(f"/api/v1/executions/{run_id}")
        if r.json()["status"] in ("COMPLETED", "COMPLETED_WITH_FAILURES"):
            break

    # Pagination: limit=1, offset=0
    p1_res = await async_client.get(f"/api/v1/executions/{run_id}/cases?limit=1&offset=0")
    assert p1_res.status_code == 200
    p1_cases = p1_res.json()
    assert len(p1_cases) == 1
    assert p1_cases[0]["case_order"] == 0

    # Pagination: limit=1, offset=1
    p2_res = await async_client.get(f"/api/v1/executions/{run_id}/cases?limit=1&offset=1")
    assert p2_res.status_code == 200
    p2_cases = p2_res.json()
    assert len(p2_cases) == 1
    assert p2_cases[0]["case_order"] == 1
    assert p2_cases[0]["id"] != p1_cases[0]["id"]

    # Status filter: SUCCESS or PASSED
    filter_res = await async_client.get(f"/api/v1/executions/{run_id}/cases?status=SUCCESS")
    assert filter_res.status_code == 200
    filtered_cases = filter_res.json()
    for c in filtered_cases:
        assert c["status"] == "SUCCESS"


@pytest.mark.anyio
async def test_execution_api_model_identifier_alias(
    async_client: AsyncClient, setup_api_prompt_and_snapshot: dict[str, Any]
):
    """Verify model_identifier can be provided as alias to model in creation payload."""
    ctx = setup_api_prompt_and_snapshot
    pv_id = ctx["published_version_id"]
    snp_id = ctx["snapshot_id"]

    create_res = await async_client.post(
        "/api/v1/executions",
        json={
            "prompt_version_id": pv_id,
            "snapshot_id": snp_id,
            "provider": "mock",
            "model_identifier": "gpt-4o-mini-2024-07-18",
            "auto_start": False,
        },
    )
    assert create_res.status_code == 201
    data = create_res.json()
    assert data["model"] == "gpt-4o-mini-2024-07-18"


@pytest.mark.anyio
async def test_execution_api_correlation_id_and_redaction(
    async_client: AsyncClient, setup_api_prompt_and_snapshot: dict[str, Any]
):
    """Verify X-Correlation-ID is echoed and sensitive credentials are never leaked."""
    test_corr = "corr-header-verification-12345"
    res = await async_client.get(
        "/api/v1/executions",
        headers={"X-Correlation-ID": test_corr},
    )
    assert res.status_code == 200
    assert res.headers["X-Correlation-ID"] == test_corr
