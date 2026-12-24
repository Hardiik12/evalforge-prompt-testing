"""Security and service authentication tests for evalforge-prompt-testing (Project 04)."""

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app.api.deps import verify_service_token
from app.core.config import settings
from app.main import app


@pytest.mark.anyio
async def test_public_health_endpoints_allow_unauthenticated():
    """Verify /health and /api/v1/health are public and do not require authentication."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Root health
        resp1 = await client.get("/health")
        assert resp1.status_code == 200
        assert resp1.json()["status"] == "ok"
        assert resp1.json()["service"] == "evalforge-prompt-testing"

        # API v1 health
        resp2 = await client.get("/api/v1/health")
        assert resp2.status_code == 200
        assert resp2.json()["status"] == "ok"


@pytest.mark.anyio
async def test_protected_routes_reject_anonymous_requests():
    """Verify protected endpoints reject requests lacking authentication with 401."""
    protected_paths = [
        ("GET", "/api/v1/prompts"),
        ("GET", "/api/v1/prompt-families"),
        ("POST", "/api/v1/prompt-families"),
        ("GET", "/api/v1/test-cases"),
        ("GET", "/api/v1/test-suites"),
        ("GET", "/api/v1/executions"),
        ("POST", "/api/v1/executions"),
    ]
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for method, path in protected_paths:
            if method == "GET":
                resp = await client.get(path)
            else:
                resp = await client.post(path, json={})
            assert resp.status_code == 401, f"{method} {path} returned {resp.status_code}, expected 401"
            assert "WWW-Authenticate" in resp.headers
            assert resp.headers["WWW-Authenticate"] == "Bearer"
            assert "authentication required" in resp.json()["detail"].lower()


@pytest.mark.anyio
async def test_protected_routes_reject_invalid_token():
    """Verify protected endpoints reject invalid service tokens with 401."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Invalid X-EvalForge-Service-Token
        resp1 = await client.get(
            "/api/v1/prompts",
            headers={"X-EvalForge-Service-Token": "invalid_bad_token_xyz"},
        )
        assert resp1.status_code == 401
        assert "authentication failed" in resp1.json()["detail"].lower()

        # Invalid Authorization Bearer
        resp2 = await client.get(
            "/api/v1/prompts",
            headers={"Authorization": "Bearer totally_wrong_bearer_token"},
        )
        assert resp2.status_code == 401
        assert "authentication failed" in resp2.json()["detail"].lower()


@pytest.mark.anyio
async def test_protected_routes_reject_malformed_authorization():
    """Verify malformed Authorization headers are rejected with 401."""
    malformed_headers = [
        {"Authorization": "Basic dXNlcjpwYXNz"},
        {"Authorization": "Token 12345678"},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer token1 token2 extra"},
        {"Authorization": ""},
    ]
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for h in malformed_headers:
            resp = await client.get("/api/v1/prompts", headers=h)
            assert resp.status_code == 401
            assert "authentication" in resp.json()["detail"].lower()


@pytest.mark.anyio
async def test_protected_routes_accept_valid_service_token():
    """Verify protected endpoints accept valid service token via header or Bearer."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Via X-EvalForge-Service-Token
        resp1 = await client.get(
            "/api/v1/prompts",
            headers={"X-EvalForge-Service-Token": settings.SERVICE_TOKEN},
        )
        assert resp1.status_code == 200

        # Via Authorization: Bearer
        resp2 = await client.get(
            "/api/v1/prompts",
            headers={"Authorization": f"Bearer {settings.SERVICE_TOKEN}"},
        )
        assert resp2.status_code == 200


@pytest.mark.anyio
async def test_fail_closed_when_token_unset(monkeypatch):
    """Verify verify_service_token fails closed with 500 when service token is unset or empty."""
    from unittest.mock import MagicMock

    mock_request = MagicMock()

    for invalid_val in [None, "", "   "]:
        monkeypatch.setattr(settings, "SERVICE_TOKEN", invalid_val)
        with pytest.raises(HTTPException) as exc_info:
            await verify_service_token(
                request=mock_request,
                x_evalforge_service_token="any_token",
            )
        assert exc_info.value.status_code == 500
        assert "misconfigured" in exc_info.value.detail.lower()


@pytest.mark.anyio
async def test_token_redaction_in_errors():
    """Verify that sensitive tokens are never echoed in error details."""
    secret_candidate = "SUPER_SECRET_PAYLOAD_TOKEN_789"
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get(
            "/api/v1/prompts",
            headers={"X-EvalForge-Service-Token": secret_candidate},
        )
        assert resp.status_code == 401
        assert secret_candidate not in resp.text
        assert settings.SERVICE_TOKEN not in resp.text

    # Production mode rejection of development default fallback tokens
    import pydantic

    from app.core.config import Settings
    with pytest.raises(pydantic.ValidationError):
        Settings(ENVIRONMENT="production")
    cfg_prod = Settings(ENVIRONMENT="production", SERVICE_TOKEN="strong_production_p04_token_256bit")
    assert cfg_prod.SERVICE_TOKEN == "strong_production_p04_token_256bit"


@pytest.mark.anyio
async def test_conflicting_dual_auth_headers_rejected():
    """Verify conflicting or malformed Authorization with valid service header returns 401."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r_conflict = await client.get(
            "/api/v1/prompts",
            headers={
                "X-EvalForge-Service-Token": settings.SERVICE_TOKEN,
                "Authorization": "Bearer different_token_value",
            },
        )
        assert r_conflict.status_code == 401
        r_malformed = await client.get(
            "/api/v1/prompts",
            headers={
                "X-EvalForge-Service-Token": settings.SERVICE_TOKEN,
                "Authorization": "Basic dXNlcjpwYXNz",
            },
        )
        assert r_malformed.status_code == 401
