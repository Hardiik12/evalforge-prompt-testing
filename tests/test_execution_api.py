"""Integration tests for Execution persistence REST API."""

import pytest
from httpx import AsyncClient


@pytest.fixture
async def published_prompt_and_snapshot(async_client: AsyncClient):
    """Create and publish a prompt version and create a suite snapshot via API."""
    # 1. Create family
    fam_res = await async_client.post(
        "/api/v1/prompts",
        json={
            "name": "API Prompt Family",
            "slug": "api-prompt-family",
            "description": "API testing prompt family",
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
                {"role": "system", "template": "You are a test assistant."},
                {"role": "user", "template": "Translate {{word}} to French."},
            ],
            "variable_definitions": [
                {"name": "word", "type": "string", "required": True},
            ],
        },
    )
    assert ver_res.status_code == 201
    ver_id = ver_res.json()["id"]

    # 3. Publish version
    pub_res = await async_client.post(f"/api/v1/prompts/{family_id}/versions/1.0.0/publish")
    assert pub_res.status_code == 200
    prompt_version_id = ver_id

    # 4. Create test suite & case
    suite_res = await async_client.post(
        "/api/v1/test-suites",
        json={"name": "API Test Suite", "description": "Suite for API testing"},
    )
    assert suite_res.status_code == 201
    suite_id = suite_res.json()["id"]

    case_res = await async_client.post(
        "/api/v1/test-cases",
        json={
            "name": "Case Apple",
            "input_variables": {"word": "apple"},
            "expected_outcomes": {"french": "pomme"},
        },
    )
    assert case_res.status_code == 201
    case_id = case_res.json()["id"]

    add_res = await async_client.post(
        f"/api/v1/test-suites/{suite_id}/cases", json={"case_id": case_id}
    )
    assert add_res.status_code == 201

    # 5. Create snapshot
    snp_res = await async_client.post(
        f"/api/v1/test-suites/{suite_id}/snapshots",
        json={"fingerprint_version": "V2"},
    )
    assert snp_res.status_code == 201
    snapshot_id = snp_res.json()["id"]

    return prompt_version_id, snapshot_id, case_id


@pytest.mark.anyio
async def test_create_and_get_execution_run_api(
    async_client: AsyncClient, published_prompt_and_snapshot
):
    """Verify execution run creation, retrieval, and listing via REST API."""
    prompt_ver_id, snapshot_id, _ = published_prompt_and_snapshot

    # Create run
    create_res = await async_client.post(
        "/api/v1/executions",
        json={
            "prompt_version_id": prompt_ver_id,
            "snapshot_id": snapshot_id,
            "provider": "openai",
            "model": "gpt-4o",
            "execution_config": {"temperature": 0.2},
            "max_budget_usd": "1.500000",
        },
    )
    assert create_res.status_code == 201
    data = create_res.json()
    run_id = data["id"]
    assert run_id.startswith("run_")
    assert data["status"] == "QUEUED"
    assert data["provider"] == "openai"
    assert data["model"] == "gpt-4o"
    assert data["execution_fingerprint"].startswith("EXEC_V1:")
    assert data["max_budget_usd"] == "1.500000"
    assert data["reserved_budget_usd"] == "0.000000"
    assert data["actual_cost_usd"] == "0.000000"

    # Get run
    get_res = await async_client.get(f"/api/v1/executions/{run_id}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == run_id

    # List runs
    list_res = await async_client.get("/api/v1/executions", params={"status": "QUEUED"})
    assert list_res.status_code == 200
    runs = list_res.json()
    assert any(r["id"] == run_id for r in runs)


@pytest.mark.anyio
async def test_execution_run_lifecycle_transitions_api(
    async_client: AsyncClient, published_prompt_and_snapshot
):
    """Verify state transitions and validation via REST API."""
    prompt_ver_id, snapshot_id, _ = published_prompt_and_snapshot

    create_res = await async_client.post(
        "/api/v1/executions",
        json={
            "prompt_version_id": prompt_ver_id,
            "snapshot_id": snapshot_id,
            "provider": "openai",
            "model": "gpt-4o",
        },
    )
    run_id = create_res.json()["id"]

    # QUEUED -> RUNNING
    run_trans = await async_client.post(
        f"/api/v1/executions/{run_id}/transitions",
        json={"target_status": "RUNNING"},
    )
    assert run_trans.status_code == 200
    assert run_trans.json()["status"] == "RUNNING"
    assert run_trans.json()["started_at"] is not None

    # RUNNING -> COMPLETED
    comp_trans = await async_client.post(
        f"/api/v1/executions/{run_id}/transitions",
        json={"target_status": "COMPLETED"},
    )
    assert comp_trans.status_code == 200
    assert comp_trans.json()["status"] == "COMPLETED"
    assert comp_trans.json()["completed_at"] is not None

    # COMPLETED -> RUNNING (invalid transition from terminal)
    invalid_trans = await async_client.post(
        f"/api/v1/executions/{run_id}/transitions",
        json={"target_status": "RUNNING"},
    )
    assert invalid_trans.status_code == 409


@pytest.mark.anyio
async def test_execution_budget_reservation_and_cost_recording_api(
    async_client: AsyncClient, published_prompt_and_snapshot
):
    """Verify budget reservation and cost recording via REST API."""
    prompt_ver_id, snapshot_id, _ = published_prompt_and_snapshot

    create_res = await async_client.post(
        "/api/v1/executions",
        json={
            "prompt_version_id": prompt_ver_id,
            "snapshot_id": snapshot_id,
            "provider": "openai",
            "model": "gpt-4o",
            "max_budget_usd": "1.000000",
        },
    )
    run_id = create_res.json()["id"]

    # Reserve 0.400000
    res_1 = await async_client.post(
        f"/api/v1/executions/{run_id}/budget/reserve",
        json={"amount_usd": "0.400000"},
    )
    assert res_1.status_code == 200
    assert res_1.json()["reserved_budget_usd"] == "0.400000"

    # Attempt to reserve 0.700000 (total 1.10 > 1.00) -> 422
    res_exceed = await async_client.post(
        f"/api/v1/executions/{run_id}/budget/reserve",
        json={"amount_usd": "0.700000"},
    )
    assert res_exceed.status_code == 422

    # Record cost: actual 0.120000, release 0.200000
    res_cost = await async_client.post(
        f"/api/v1/executions/{run_id}/budget/record-cost",
        json={
            "actual_cost_usd": "0.120000",
            "released_reservation_usd": "0.200000",
            "input_tokens": 120,
            "output_tokens": 60,
        },
    )
    assert res_cost.status_code == 200
    assert res_cost.json()["actual_cost_usd"] == "0.120000"
    assert res_cost.json()["reserved_budget_usd"] == "0.200000"
    assert res_cost.json()["total_input_tokens"] == 120
    assert res_cost.json()["total_output_tokens"] == 60
    assert res_cost.json()["total_tokens"] == 180


@pytest.mark.anyio
async def test_case_results_attempts_assertions_and_events_api(
    async_client: AsyncClient, published_prompt_and_snapshot
):
    """Verify sub-entity CRUD and listings via REST API."""
    prompt_ver_id, snapshot_id, case_source_id = published_prompt_and_snapshot

    create_run = await async_client.post(
        "/api/v1/executions",
        json={
            "prompt_version_id": prompt_ver_id,
            "snapshot_id": snapshot_id,
            "provider": "openai",
            "model": "gpt-4o",
        },
    )
    run_id = create_run.json()["id"]

    # 1. Create Case Result
    create_case_res = await async_client.post(
        f"/api/v1/executions/{run_id}/cases",
        json={
            "test_case_source_id": case_source_id,
            "case_order": 0,
            "rendered_prompt": [{"role": "user", "content": "Translate apple to French."}],
            "status": "QUEUED",
        },
    )
    assert create_case_res.status_code == 201
    case_res_data = create_case_res.json()
    case_res_id = case_res_data["id"]
    assert case_res_id.startswith("ecr_")

    # 2. List Case Results
    list_cases_res = await async_client.get(f"/api/v1/executions/{run_id}/cases")
    assert list_cases_res.status_code == 200
    assert len(list_cases_res.json()) == 1

    # 3. Patch Case Result
    patch_case_res = await async_client.patch(
        f"/api/v1/executions/cases/{case_res_id}",
        json={
            "status": "SUCCESS",
            "response_content": "pomme",
            "input_tokens": 15,
            "output_tokens": 5,
            "latency_ms": 110,
            "actual_cost_usd": "0.000100",
        },
    )
    assert patch_case_res.status_code == 200
    assert patch_case_res.json()["status"] == "SUCCESS"
    assert patch_case_res.json()["response_content"] == "pomme"

    # 4. Create Provider Attempt
    create_att_res = await async_client.post(
        f"/api/v1/executions/cases/{case_res_id}/attempts",
        json={
            "provider": "openai",
            "model": "gpt-4o",
            "attempt_number": 1,
            "status": "SUCCESS",
            "http_status": 200,
            "latency_ms": 110,
            "input_tokens": 15,
            "output_tokens": 5,
            "actual_cost_usd": "0.000100",
        },
    )
    assert create_att_res.status_code == 201
    att_id = create_att_res.json()["id"]
    assert att_id.startswith("att_")

    # 5. List Provider Attempts
    list_att_res = await async_client.get(f"/api/v1/executions/cases/{case_res_id}/attempts")
    assert list_att_res.status_code == 200
    assert len(list_att_res.json()) == 1

    # 6. Create Assertion Result
    create_asr_res = await async_client.post(
        f"/api/v1/executions/cases/{case_res_id}/assertions",
        json={
            "assertion_type": "EXACT_MATCH",
            "assertion_specification": {"expected": "pomme"},
            "status": "PASSED",
            "score": 1.0,
            "expected_value": "pomme",
            "actual_value": "pomme",
        },
    )
    assert create_asr_res.status_code == 201
    asr_id = create_asr_res.json()["id"]
    assert asr_id.startswith("asr_")

    # 7. List Assertion Results
    list_asr_res = await async_client.get(f"/api/v1/executions/cases/{case_res_id}/assertions")
    assert list_asr_res.status_code == 200
    assert len(list_asr_res.json()) == 1

    # 8. Create Execution Event
    create_evt_res = await async_client.post(
        f"/api/v1/executions/{run_id}/events",
        json={
            "execution_run_id": run_id,
            "execution_case_result_id": case_res_id,
            "event_type": "CASE_ASSERTIONS_EVALUATED",
            "event_data": {"passed": True, "total": 1},
        },
    )
    assert create_evt_res.status_code == 201
    evt_id = create_evt_res.json()["id"]
    assert evt_id.startswith("evt_")

    # 9. List Execution Events
    list_evt_res = await async_client.get(f"/api/v1/executions/{run_id}/events")
    assert list_evt_res.status_code == 200
    # Includes initial RUN_QUEUED event and new event
    assert len(list_evt_res.json()) >= 2


@pytest.mark.anyio
async def test_secret_detection_via_event_api(
    async_client: AsyncClient, published_prompt_and_snapshot
):
    """Verify that posting credentials in event_data returns 422 Unprocessable Entity."""
    prompt_ver_id, snapshot_id, _ = published_prompt_and_snapshot

    create_run = await async_client.post(
        "/api/v1/executions",
        json={
            "prompt_version_id": prompt_ver_id,
            "snapshot_id": snapshot_id,
            "provider": "openai",
            "model": "gpt-4o",
        },
    )
    run_id = create_run.json()["id"]

    secret_evt_res = await async_client.post(
        f"/api/v1/executions/{run_id}/events",
        json={
            "execution_run_id": run_id,
            "event_type": "DEBUG_LOG",
            "event_data": {"token": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.t-ae75w"},
        },
    )
    assert secret_evt_res.status_code == 422
    assert "Potential credentials or secrets detected" in secret_evt_res.json()["message"]
