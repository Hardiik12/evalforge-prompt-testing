"""Lifecycle, cancellation, and shutdown tests for ExecutionTaskManager and ExecutionRunnerService."""

import asyncio
from unittest.mock import MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.execution import ExecutionRunCreate
from app.schemas.prompt import (
    MessageTemplate,
    PromptFamilyCreate,
    PromptVersionCreate,
    VariableDefinition,
    VariableType,
)
from app.services.dataset_service import DatasetService
from app.services.execution_service import ExecutionService
from app.services.prompt_service import PromptService
from app.services.provider_service import ProviderAdapterFactory
from app.services.task_manager import ExecutionTaskManager


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def setup_lifecycle_env():
    """Create in-memory SQLite database, prompt, and test cases."""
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

        fam = await prompt_svc.create_prompt_family(
            PromptFamilyCreate(name="Life Family", slug="life-family")
        )
        pv = await prompt_svc.create_prompt_version(
            fam.id,
            PromptVersionCreate(
                version_number="1.0.0",
                messages=[MessageTemplate(role="user", template="Hello {{ name }}")],
                variable_definitions=[
                    VariableDefinition(name="name", type=VariableType.STRING, required=True)
                ],
                change_description="Initial",
            ),
        )
        pub = await prompt_svc.publish_prompt_version(fam.id, pv.id)

        suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Life Suite"))
        for i in range(4):
            tc = await dataset_svc.create_test_case(
                TestCaseCreate(name=f"Case {i}", input_variables={"name": f"Name_{i}"})
            )
            await dataset_svc.add_case_to_suite(suite.id, tc.id)

        snap = await dataset_svc.create_snapshot(suite.id)

        yield {
            "session_factory": session_factory,
            "prompt_version_id": pub.id,
            "snapshot_id": snap.id,
        }

    await engine.dispose()


@pytest.mark.anyio
async def test_task_manager_normal_completion(setup_lifecycle_env):
    """Verify normal completion: task executes in background, transitions to COMPLETED, and cleans up task registry."""
    session_factory = setup_lifecycle_env["session_factory"]
    pv_id = setup_lifecycle_env["prompt_version_id"]
    snp_id = setup_lifecycle_env["snapshot_id"]

    tm = ExecutionTaskManager()

    async with session_factory() as session:
        exec_svc = ExecutionService(session)
        run = await exec_svc.create_execution_run(
            ExecutionRunCreate(
                prompt_version_id=pv_id,
                snapshot_id=snp_id,
                provider="mock",
                model="mock-model",
            )
        )

    task = tm.dispatch_execution(run.id, session_factory=session_factory)
    assert tm.is_running(run.id) is True
    assert tm.active_task_count == 1

    await task

    # Task done callback should have cleaned up the task
    assert tm.is_running(run.id) is False
    assert tm.active_task_count == 0

    async with session_factory() as session:
        exec_svc = ExecutionService(session)
        finished_run = await exec_svc.get_execution_run(run.id)
        assert finished_run.status == "COMPLETED"
        assert finished_run.completed_at is not None


@pytest.mark.anyio
async def test_cancellation_before_dispatch(setup_lifecycle_env):
    """Verify cancellation before execution starts immediately transitions run to CANCELLED with 0 attempts."""
    session_factory = setup_lifecycle_env["session_factory"]
    pv_id = setup_lifecycle_env["prompt_version_id"]
    snp_id = setup_lifecycle_env["snapshot_id"]

    async with session_factory() as session:
        exec_svc = ExecutionService(session)
        run = await exec_svc.create_execution_run(
            ExecutionRunCreate(
                prompt_version_id=pv_id,
                snapshot_id=snp_id,
                provider="mock",
                model="mock-model",
            )
        )
        # Cancel while still QUEUED
        cancelled = await exec_svc.cancel_execution(run.id)
        assert cancelled.status == "CANCELLED"
        assert cancelled.failure_code == "USER_CANCELLED"


@pytest.mark.anyio
async def test_cancellation_during_execution_partial_completion(setup_lifecycle_env):
    """Verify cooperative cancellation during execution: completed cases stay SUCCESS, unstarted become CANCELLED."""
    session_factory = setup_lifecycle_env["session_factory"]
    pv_id = setup_lifecycle_env["prompt_version_id"]
    snp_id = setup_lifecycle_env["snapshot_id"]

    from app.core.provider.types import ProviderResponse, ProviderUsage

    slow_adapter = MagicMock()

    call_count = 0

    async def _slow_generate(req):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return ProviderResponse(
                request_id="req-fast",
                text_content="Hello fast",
                usage=ProviderUsage(input_tokens=10, output_tokens=10),
                latency_ms=10,
                model="mock-model",
                provider="mock",
            )
        await asyncio.sleep(0.2)
        return ProviderResponse(
            request_id="req-slow",
            text_content="Hello delayed",
            usage=ProviderUsage(input_tokens=10, output_tokens=10),
            latency_ms=200,
            model="mock-model",
            provider="mock",
        )

    slow_adapter.generate = _slow_generate
    factory = ProviderAdapterFactory()
    factory.register("mock", lambda cfg: slow_adapter)

    tm = ExecutionTaskManager(provider_factory=factory)

    async with session_factory() as session:
        exec_svc = ExecutionService(session)
        run = await exec_svc.create_execution_run(
            ExecutionRunCreate(
                prompt_version_id=pv_id,
                snapshot_id=snp_id,
                provider="mock",
                model="mock-model",
                execution_config={"max_concurrency": 1},
            )
        )

    task = tm.dispatch_execution(run.id, session_factory=session_factory)

    # Allow Case 1 to complete and Case 2 to enter sleep, then request cancellation
    await asyncio.sleep(0.05)
    tm.request_cancellation(run.id)

    await task

    async with session_factory() as session:
        exec_svc = ExecutionService(session)
        finished = await exec_svc.get_execution_run(run.id)
        assert finished.status == "CANCELLED"
        assert finished.failure_code == "USER_CANCELLED"

        cases = await exec_svc.list_case_results(run.id)
        completed_cases = [c for c in cases if c.status == "SUCCESS"]
        cancelled_cases = [c for c in cases if c.status == "CANCELLED"]
        assert len(completed_cases) >= 1
        assert len(cancelled_cases) >= 1


@pytest.mark.anyio
async def test_application_shutdown_while_work_is_active(setup_lifecycle_env):
    """Verify application shutdown while work is in flight cancels active tasks and records WORKER_SHUTDOWN status."""
    session_factory = setup_lifecycle_env["session_factory"]
    pv_id = setup_lifecycle_env["prompt_version_id"]
    snp_id = setup_lifecycle_env["snapshot_id"]

    from app.core.provider.types import ProviderResponse, ProviderUsage

    slow_adapter = MagicMock()

    async def _slow_generate(req):
        await asyncio.sleep(0.5)
        return ProviderResponse(
            request_id="req-shutdown",
            text_content="Hello delayed",
            usage=ProviderUsage(input_tokens=10, output_tokens=10),
            latency_ms=500,
            model="mock-model",
            provider="mock",
        )

    slow_adapter.generate = _slow_generate
    factory = ProviderAdapterFactory()
    factory.register("mock", lambda cfg: slow_adapter)

    tm = ExecutionTaskManager(provider_factory=factory)

    async with session_factory() as session:
        exec_svc = ExecutionService(session)
        run = await exec_svc.create_execution_run(
            ExecutionRunCreate(
                prompt_version_id=pv_id,
                snapshot_id=snp_id,
                provider="mock",
                model="mock-model",
                execution_config={"max_concurrency": 1},
            )
        )

    # Dispatch task
    _ = tm.dispatch_execution(run.id, session_factory=session_factory)
    assert tm.active_task_count == 1

    # Allow task to enter running state
    await asyncio.sleep(0.05)

    # Simulate application shutdown while provider is in-flight
    await tm.shutdown(timeout_seconds=0.1)

    assert tm.active_task_count == 0

    # Verify run was marked CANCELLED with WORKER_SHUTDOWN, NEVER COMPLETED
    async with session_factory() as session:
        exec_svc = ExecutionService(session)
        finished = await exec_svc.get_execution_run(run.id)
        assert finished.status == "CANCELLED"
        assert finished.failure_code == "WORKER_SHUTDOWN"
        assert "interrupted" in (finished.failure_summary or "").lower()
