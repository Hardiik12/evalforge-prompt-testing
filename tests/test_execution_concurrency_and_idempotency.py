"""Concurrency and atomic idempotency-key claiming tests for execution intake."""

import asyncio
from typing import Any
from unittest.mock import MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db, get_session_factory, get_task_manager
from app.db.base import Base
from app.db.models.execution import ExecutionRun
from app.main import app
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.prompt import (
    MessageTemplate,
    PromptFamilyCreate,
    PromptVersionCreate,
    VariableDefinition,
    VariableType,
)
from app.services.dataset_service import DatasetService
from app.services.prompt_service import PromptService
from app.services.task_manager import ExecutionTaskManager


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def setup_test_data():
    """Create in-memory SQLite database and published prompt version + frozen snapshot."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        prompt_svc = PromptService(session)
        dataset_svc = DatasetService(session)

        # Prompt
        fam = await prompt_svc.create_prompt_family(
            PromptFamilyCreate(
                name="Idemp Test Family",
                slug="idemp-family",
                description="Testing concurrent idempotency",
            )
        )
        pv = await prompt_svc.create_prompt_version(
            fam.id,
            PromptVersionCreate(
                version_number="1.0.0",
                messages=[MessageTemplate(role="user", template="Translate to French: {{ text }}")],
                variable_definitions=[
                    VariableDefinition(
                        name="text",
                        type=VariableType.STRING,
                        required=True,
                        description="Text to translate",
                    )
                ],
                change_description="Initial",
            ),
        )
        published = await prompt_svc.publish_prompt_version(fam.id, pv.id)

        # Suite & Snapshot
        suite = await dataset_svc.create_test_suite(
            TestSuiteCreate(
                name="Idemp Suite",
                slug="idemp-suite",
                description="Suite for concurrency tests",
            )
        )
        tc = await dataset_svc.create_test_case(
            TestCaseCreate(
                name="Case Apple",
                input_variables={"text": "apple"},
                expected_outcomes={"assertions": [{"type": "contains", "value": "pomme"}]},
            )
        )
        await dataset_svc.add_case_to_suite(suite.id, tc.id)
        snapshot = await dataset_svc.create_snapshot(suite.id)

        yield {
            "engine": engine,
            "session_factory": session_factory,
            "prompt_version_id": published.id,
            "snapshot_id": snapshot.id,
        }

    await engine.dispose()


@pytest.mark.anyio
async def test_concurrent_same_key_requests_single_execution_and_dispatch(setup_test_data):
    """Verify that multiple concurrent requests with identical idempotency-key and payload

    result in exactly ONE persisted ExecutionRun and exactly ONE task dispatch.
    """
    session_factory = setup_test_data["session_factory"]
    pv_id = setup_test_data["prompt_version_id"]
    snp_id = setup_test_data["snapshot_id"]

    mock_task_manager = MagicMock(spec=ExecutionTaskManager)
    dispatched_run_ids = []

    def _mock_dispatch(run_id: str, session_factory: Any):
        dispatched_run_ids.append(run_id)
        mock_task = MagicMock()
        return mock_task

    mock_task_manager.dispatch_execution.side_effect = _mock_dispatch

    async def _get_test_session():
        async with session_factory() as sess:
            yield sess

    app.dependency_overrides[get_db] = _get_test_session
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_task_manager] = lambda: mock_task_manager

    shared_idemp_key = "concurrent-claim-key-001"
    payload = {
        "prompt_version_id": pv_id,
        "snapshot_id": snp_id,
        "provider": "mock",
        "model": "mock-model",
        "idempotency_key": shared_idemp_key,
        "auto_start": True,
    }

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"X-EvalForge-Service-Token": "dev_secret_token_123"},
    ) as client:
        # Launch 5 concurrent creation requests with identical payload and idempotency key
        responses = await asyncio.gather(
            client.post("/api/v1/executions", json=payload),
            client.post("/api/v1/executions", json=payload),
            client.post("/api/v1/executions", json=payload),
            client.post("/api/v1/executions", json=payload),
            client.post("/api/v1/executions", json=payload),
        )

    app.dependency_overrides.clear()

    # Verify all responses succeeded (one 201 Created, four 200 OK)
    status_codes = [r.status_code for r in responses]
    assert 201 in status_codes
    assert all(code in (200, 201) for code in status_codes)

    # All responses must return the EXACT same execution ID
    returned_ids = {r.json()["id"] for r in responses}
    assert len(returned_ids) == 1
    shared_run_id = returned_ids.pop()

    # Query DB directly: verify exactly ONE row exists with this idempotency key
    async with session_factory() as verify_session:
        stmt = select(ExecutionRun).where(ExecutionRun.idempotency_key == shared_idemp_key)
        res = await verify_session.execute(stmt)
        persisted_runs = res.scalars().all()
        assert len(persisted_runs) == 1
        assert persisted_runs[0].id == shared_run_id

    # Verify task dispatch count: exactly ONE background task was dispatched
    assert len(dispatched_run_ids) == 1
    assert dispatched_run_ids[0] == shared_run_id


@pytest.mark.anyio
async def test_concurrent_same_key_different_payload_conflict(setup_test_data):
    """Verify that requests with the same idempotency key but differing payloads return HTTP 409 Conflict."""
    session_factory = setup_test_data["session_factory"]
    pv_id = setup_test_data["prompt_version_id"]
    snp_id = setup_test_data["snapshot_id"]

    mock_task_manager = MagicMock(spec=ExecutionTaskManager)
    mock_task_manager.dispatch_execution.return_value = MagicMock()

    async def _get_test_session():
        async with session_factory() as sess:
            yield sess

    app.dependency_overrides[get_db] = _get_test_session
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_task_manager] = lambda: mock_task_manager

    idemp_key = "conflict-key-002"
    payload_a = {
        "prompt_version_id": pv_id,
        "snapshot_id": snp_id,
        "provider": "mock",
        "model": "mock-model-a",
        "idempotency_key": idemp_key,
        "auto_start": False,
    }
    payload_b = {
        "prompt_version_id": pv_id,
        "snapshot_id": snp_id,
        "provider": "mock",
        "model": "mock-model-b",  # Differing model parameter
        "idempotency_key": idemp_key,
        "auto_start": False,
    }

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"X-EvalForge-Service-Token": "dev_secret_token_123"},
    ) as client:
        res_a = await client.post("/api/v1/executions", json=payload_a)
        assert res_a.status_code == 201

        res_b = await client.post("/api/v1/executions", json=payload_b)
        assert res_b.status_code == 409
        err_json = res_b.json()
        assert err_json["error_code"] == "IDEMPOTENCY_PAYLOAD_CONFLICT"

    app.dependency_overrides.clear()

    # Exactly one run persisted
    async with session_factory() as verify_session:
        stmt = select(ExecutionRun).where(ExecutionRun.idempotency_key == idemp_key)
        res = await verify_session.execute(stmt)
        assert len(res.scalars().all()) == 1


@pytest.mark.anyio
async def test_failed_creation_transaction_leaves_no_unusable_idempotency_record(
    setup_test_data,
):
    """Verify that if an initial creation transaction fails validation,

    no unusable idempotency key remains, allowing subsequent valid requests with the same key.
    """
    session_factory = setup_test_data["session_factory"]
    pv_id = setup_test_data["prompt_version_id"]
    snp_id = setup_test_data["snapshot_id"]

    mock_task_manager = MagicMock(spec=ExecutionTaskManager)
    mock_task_manager.dispatch_execution.return_value = MagicMock()

    async def _get_test_session():
        async with session_factory() as sess:
            yield sess

    app.dependency_overrides[get_db] = _get_test_session
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_task_manager] = lambda: mock_task_manager

    idemp_key = "failed-tx-recycle-key-003"
    invalid_payload = {
        "prompt_version_id": "0194e820-0000-7000-8000-000000000999",  # Non-existent
        "snapshot_id": snp_id,
        "provider": "mock",
        "model": "mock-model",
        "idempotency_key": idemp_key,
        "auto_start": False,
    }

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"X-EvalForge-Service-Token": "dev_secret_token_123"},
    ) as client:
        # First attempt fails with 404
        res_fail = await client.post("/api/v1/executions", json=invalid_payload)
        assert res_fail.status_code == 404

        # Verify no orphan record exists
        async with session_factory() as verify_session:
            stmt = select(ExecutionRun).where(ExecutionRun.idempotency_key == idemp_key)
            res = await verify_session.execute(stmt)
            assert res.scalar_one_or_none() is None

        # Second attempt with same key but valid payload succeeds with 201 Created
        valid_payload = {
            "prompt_version_id": pv_id,
            "snapshot_id": snp_id,
            "provider": "mock",
            "model": "mock-model",
            "idempotency_key": idemp_key,
            "auto_start": False,
        }
        res_ok = await client.post("/api/v1/executions", json=valid_payload)
        assert res_ok.status_code == 201
        assert res_ok.json()["idempotency_key"] == idemp_key

    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_retry_after_ambiguous_response_returns_existing_execution(setup_test_data):
    """Verify that a retry after an ambiguous API response returns the existing execution (200 OK)."""
    session_factory = setup_test_data["session_factory"]
    pv_id = setup_test_data["prompt_version_id"]
    snp_id = setup_test_data["snapshot_id"]

    mock_task_manager = MagicMock(spec=ExecutionTaskManager)
    mock_task_manager.dispatch_execution.return_value = MagicMock()

    async def _get_test_session():
        async with session_factory() as sess:
            yield sess

    app.dependency_overrides[get_db] = _get_test_session
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_task_manager] = lambda: mock_task_manager

    idemp_key = "ambiguous-retry-key-004"
    payload = {
        "prompt_version_id": pv_id,
        "snapshot_id": snp_id,
        "provider": "mock",
        "model": "mock-model",
        "idempotency_key": idemp_key,
        "auto_start": False,
    }

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"X-EvalForge-Service-Token": "dev_secret_token_123"},
    ) as client:
        # Initial request
        res1 = await client.post("/api/v1/executions", json=payload)
        assert res1.status_code == 201
        run_id = res1.json()["id"]

        # Retry request (identical payload and key)
        res2 = await client.post("/api/v1/executions", json=payload)
        assert res2.status_code == 200
        assert res2.json()["id"] == run_id

    app.dependency_overrides.clear()
