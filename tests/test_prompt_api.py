"""Integration tests for the Prompt Registry REST API."""

import pytest
from httpx import AsyncClient


@pytest.mark.anyio
async def test_health_endpoints(async_client: AsyncClient):
    """Verify root /health and /api/v1/health return expected payload."""
    res1 = await async_client.get("/health")
    assert res1.status_code == 200
    assert res1.json()["status"] == "ok"
    assert res1.json()["service"] == "evalforge-prompt-testing"

    res2 = await async_client.get("/api/v1/health")
    assert res2.status_code == 200
    assert res2.json()["status"] == "ok"


@pytest.mark.anyio
async def test_correlation_id_header(async_client: AsyncClient):
    """Verify X-Correlation-ID header is echoed or generated."""
    # Custom correlation ID
    res = await async_client.get("/health", headers={"X-Correlation-ID": "test-corr-12345"})
    assert res.headers.get("X-Correlation-ID") == "test-corr-12345"

    # Auto-generated correlation ID
    res2 = await async_client.get("/health")
    assert "X-Correlation-ID" in res2.headers
    assert res2.headers["X-Correlation-ID"].startswith("corr_")


@pytest.mark.anyio
async def test_full_api_prompt_workflow(async_client: AsyncClient):
    """Execute end-to-end API lifecycle: create family, version, publish, render, and immutability checks."""
    # 1. Create family
    family_res = await async_client.post(
        "/api/v1/prompt-families",
        json={
            "slug": "api-triage",
            "name": "API Support Triage",
            "description": "Triage customer API integration questions.",
            "tags": ["api", "support"],
        },
    )
    assert family_res.status_code == 201
    family_data = family_res.json()
    family_id = family_data["id"]
    assert family_data["slug"] == "api-triage"
    assert family_data["prompt_family_id"] == family_id

    # 2. Get family
    get_res = await async_client.get(f"/api/v1/prompt-families/{family_id}")
    assert get_res.status_code == 200
    assert get_res.json()["name"] == "API Support Triage"

    # 3. Create version 1.0.0 draft
    version_res = await async_client.post(
        f"/api/v1/prompt-families/{family_id}/versions",
        json={
            "version_number": "1.0.0",
            "change_summary": "Initial draft",
            "messages": [
                {
                    "role": "system",
                    "template": "You are an API technical specialist.",
                },
                {
                    "role": "user",
                    "template": "Client: {{ client_id }}\nEndpoint: {{ endpoint }}\nStatus: {{ status_code }}",
                },
            ],
            "variable_definitions": [
                {
                    "name": "client_id",
                    "type": "string",
                    "is_required": True,
                },
                {
                    "name": "endpoint",
                    "type": "string",
                    "is_required": True,
                },
                {
                    "name": "status_code",
                    "type": "number",
                    "is_required": False,
                    "default": 200,
                },
            ],
        },
    )
    assert version_res.status_code == 201
    v_data = version_res.json()
    assert v_data["version_number"] == "1.0.0"
    assert v_data["status"] == "DRAFT"
    assert v_data["prompt_fingerprint"].startswith("PROMPT_V1:")

    # 4. Update draft version
    patch_res = await async_client.patch(
        f"/api/v1/prompt-families/{family_id}/versions/1.0.0",
        json={"change_summary": "Revised draft summary"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["change_summary"] == "Revised draft summary"

    # 5. Render draft version
    render_res = await async_client.post(
        f"/api/v1/prompt-families/{family_id}/versions/1.0.0/render",
        json={
            "variables": {
                "client_id": "cli_999",
                "endpoint": "/api/v1/webhooks",
                "status_code": 500,
            }
        },
    )
    assert render_res.status_code == 200
    render_data = render_res.json()
    assert len(render_data["rendered_messages"]) == 2
    assert "Client: cli_999" in render_data["rendered_messages"][1]["content"]
    assert "Status: 500" in render_data["rendered_messages"][1]["content"]
    assert render_data["estimated_tokens"] > 0

    # 6. Publish version 1.0.0
    pub_res = await async_client.post(f"/api/v1/prompt-families/{family_id}/versions/1.0.0/publish")
    assert pub_res.status_code == 200
    assert pub_res.json()["status"] == "PUBLISHED"
    assert pub_res.json()["published_at"] is not None

    # 7. Attempt update on published version -> Expect 409 Conflict ProblemDetails
    bad_update = await async_client.patch(
        f"/api/v1/prompt-families/{family_id}/versions/1.0.0",
        json={"change_summary": "Illegal modification"},
    )
    assert bad_update.status_code == 409
    err = bad_update.json()
    assert err["error_code"] == "PROMPT_IMMUTABILITY_VIOLATION"
    assert "remediation" in err

    # 8. Attempt delete on published version -> Expect 409 Conflict
    bad_delete = await async_client.delete(f"/api/v1/prompt-families/{family_id}/versions/1.0.0")
    assert bad_delete.status_code == 409
    assert bad_delete.json()["error_code"] == "PROMPT_IMMUTABILITY_VIOLATION"

    # 9. Render with missing required variable -> Expect 422 Unprocessable Entity ProblemDetails
    bad_render = await async_client.post(
        f"/api/v1/prompt-families/{family_id}/versions/1.0.0/render",
        json={"variables": {"status_code": 200}},  # missing client_id & endpoint
    )
    assert bad_render.status_code == 422
    assert bad_render.json()["error_code"] == "TEMPLATE_RENDER_ERROR"


@pytest.mark.anyio
async def test_prompts_alias_routes(async_client: AsyncClient):
    """Verify /api/v1/prompts works identically to /api/v1/prompt-families."""
    res = await async_client.post(
        "/api/v1/prompts",
        json={
            "slug": "alias-test",
            "name": "Alias Test Prompt",
        },
    )
    assert res.status_code == 201
    assert res.json()["slug"] == "alias-test"

    list_res = await async_client.get("/api/v1/prompts")
    assert list_res.status_code == 200
    assert any(p["slug"] == "alias-test" for p in list_res.json())
