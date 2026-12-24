"""Unit and integration tests for atomic budget reservation, concurrent protection,

reconciliation, reservation release on failure/cancellation, and pricing snapshot auditability.
"""

from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.provider.mock_adapter import MockProviderAdapter, MockRule
from app.core.provider.pricing import get_pricing_snapshot
from app.db.base import Base
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.execution import (
    ExecutionRunCreate,
)
from app.schemas.prompt import (
    MessageTemplate,
    PromptFamilyCreate,
    PromptVersionCreate,
    VariableDefinition,
    VariableType,
)
from app.services.dataset_service import DatasetService
from app.services.execution_runner_service import ExecutionRunnerService
from app.services.execution_service import ExecutionService
from app.services.prompt_service import PromptService
from app.services.provider_service import ProviderAdapterFactory


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def setup_budget_env():
    """Create in-memory SQLite database, prompt version, and test suite."""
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

        family = await prompt_svc.create_prompt_family(
            PromptFamilyCreate(name="Budget Family", slug="budget-family")
        )
        pv = await prompt_svc.create_prompt_version(
            family.id,
            PromptVersionCreate(
                version_number="1.0.0",
                messages=[MessageTemplate(role="user", template="Hello {{ name }}")],
                variable_definitions=[
                    VariableDefinition(name="name", type=VariableType.STRING, required=True)
                ],
                change_description="Initial",
            ),
        )
        published = await prompt_svc.publish_prompt_version(family.id, pv.id)

        suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Budget Suite"))
        for i in range(4):
            tc = await dataset_svc.create_test_case(
                TestCaseCreate(name=f"Case {i}", input_variables={"name": f"User_{i}"})
            )
            await dataset_svc.add_case_to_suite(suite.id, tc.id)

        snapshot = await dataset_svc.create_snapshot(suite.id)

        yield {
            "session_factory": session_factory,
            "session": session,
            "prompt_version_id": published.id,
            "snapshot_id": snapshot.id,
        }

    await engine.dispose()


@pytest.mark.anyio
async def test_budget_reservation_prevents_concurrent_double_spend(setup_budget_env):
    """Verify concurrent cases cannot independently consume the same remaining budget:

    total budget is $0.08, each case estimated at $0.05, so only ONE case can reserve.
    """
    session_factory = setup_budget_env["session_factory"]
    pv_id = setup_budget_env["prompt_version_id"]
    snp_id = setup_budget_env["snapshot_id"]

    async with session_factory() as session:
        exec_svc = ExecutionService(session)

        # Budget of $0.08 USD, each case estimates $0.05 USD
        run = await exec_svc.create_execution_run(
            ExecutionRunCreate(
                prompt_version_id=pv_id,
                snapshot_id=snp_id,
                provider="mock",
                model="mock-model",
                execution_config={
                    "concurrency_limit": 4,
                    "simulated_cost_per_case": "0.050000",
                },
                max_budget_usd=Decimal("0.080000"),
            )
        )

        mock_adapter = MockProviderAdapter(
            default_rule=MockRule(response_text="Hello user", input_tokens=10, output_tokens=10)
        )
        factory = ProviderAdapterFactory()
        factory.register("mock", lambda cfg: mock_adapter)

        runner = ExecutionRunnerService(session=session, provider_factory=factory)
        completed_run = await runner.execute_run(run.id)

        # Run halted with failures due to budget cap
        assert completed_run.status == "COMPLETED_WITH_FAILURES"
        assert completed_run.failure_code == "BUDGET_EXCEEDED"

        cases = await exec_svc.list_case_results(run.id)
        assert len(cases) == 4

        # Exactly 1 case succeeded; other 3 cancelled due to budget reservation failure
        success_cases = [c for c in cases if c.status == "SUCCESS"]
        budget_cancelled = [
            c for c in cases if c.status == "CANCELLED" and c.failure_code == "BUDGET_EXCEEDED"
        ]

        assert len(success_cases) == 1
        assert len(budget_cancelled) == 3
        # Reservation cleanly reconciled back to 0.000000
        assert completed_run.reserved_budget_usd == Decimal("0.000000")


@pytest.mark.anyio
async def test_budget_reservation_reconciliation_and_separate_persistence(setup_budget_env):
    """Verify that estimated cost, actual cost, and reservation state are persisted separately

    and reservations are reconciled to 0.000000 after case completion.
    """
    session_factory = setup_budget_env["session_factory"]
    pv_id = setup_budget_env["prompt_version_id"]
    snp_id = setup_budget_env["snapshot_id"]

    async with session_factory() as session:
        exec_svc = ExecutionService(session)

        run = await exec_svc.create_execution_run(
            ExecutionRunCreate(
                prompt_version_id=pv_id,
                snapshot_id=snp_id,
                provider="mock",
                model="mock-model",
                execution_config={
                    "concurrency_limit": 1,
                    "simulated_cost_per_case": "0.020000",
                },
                max_budget_usd=Decimal("1.000000"),
            )
        )

        mock_adapter = MockProviderAdapter(
            default_rule=MockRule(response_text="Hello user", input_tokens=50, output_tokens=50)
        )
        factory = ProviderAdapterFactory()
        factory.register("mock", lambda cfg: mock_adapter)

        runner = ExecutionRunnerService(session=session, provider_factory=factory)
        completed_run = await runner.execute_run(run.id)

        assert completed_run.status == "COMPLETED"
        assert completed_run.reserved_budget_usd == Decimal("0.000000")

        cases = await exec_svc.list_case_results(run.id)
        for c in cases:
            # Estimated cost is persisted
            assert c.estimated_cost_usd == Decimal("0.020000")
            # Actual cost is persisted separately
            assert isinstance(c.actual_cost_usd, Decimal)

        # Summary reports both separately
        summary = await runner.get_execution_summary(run.id)
        assert summary["estimated_cost_usd"] == Decimal("0.080000")  # 4 * 0.02
        assert summary["reserved_budget_usd"] == Decimal("0.000000")
        assert summary["is_simulated_cost"] is True


@pytest.mark.anyio
async def test_budget_reservation_released_on_provider_failure(setup_budget_env):
    """Verify that when a provider throws an unrecoverable failure, the held reservation is released."""
    session_factory = setup_budget_env["session_factory"]
    pv_id = setup_budget_env["prompt_version_id"]
    snp_id = setup_budget_env["snapshot_id"]

    async with session_factory() as session:
        exec_svc = ExecutionService(session)

        run = await exec_svc.create_execution_run(
            ExecutionRunCreate(
                prompt_version_id=pv_id,
                snapshot_id=snp_id,
                provider="mock",
                model="mock-model",
                execution_config={
                    "concurrency_limit": 1,
                    "simulated_cost_per_case": "0.050000",
                },
                max_budget_usd=Decimal("1.000000"),
            )
        )

        mock_adapter = MagicMock()
        from app.core.provider.exceptions import ProviderUnavailableError

        async def _failing_generate(req):
            raise ProviderUnavailableError(
                message="Upstream outage", provider="mock", model="mock-model", http_status=503
            )

        mock_adapter.generate = _failing_generate

        factory = ProviderAdapterFactory()
        factory.register("mock", lambda cfg: mock_adapter)

        runner = ExecutionRunnerService(session=session, provider_factory=factory)
        completed_run = await runner.execute_run(run.id)

        assert completed_run.status == "COMPLETED_WITH_FAILURES"
        # Reservation was cleanly released despite provider failures
        assert completed_run.reserved_budget_usd == Decimal("0.000000")
        assert completed_run.actual_cost_usd == Decimal("0.000000")

        cases = await exec_svc.list_case_results(run.id)
        assert all(c.status == "FAILED" for c in cases)


@pytest.mark.anyio
async def test_pricing_snapshot_auditability_and_simulated_cost(setup_budget_env):
    """Verify that historical pricing snapshot records currency, rates, effective date,

    and distinguishes simulated mock costs from real provider expenditures.
    """
    # 1. Mock pricing snapshot
    mock_snap = get_pricing_snapshot("mock", "mock-model")
    assert mock_snap["provider"] == "mock"
    assert mock_snap["currency"] == "USD"
    assert mock_snap["is_simulated_cost"] is True
    assert mock_snap["pricing_source"] == "evalforge_official_provider_catalog"

    # 2. OpenAI live pricing snapshot
    openai_snap = get_pricing_snapshot("openai", "gpt-4o-mini")
    assert openai_snap["provider"] == "openai"
    assert openai_snap["model"] == "gpt-4o-mini"
    assert openai_snap["currency"] == "USD"
    assert openai_snap["is_simulated_cost"] is False
    assert Decimal(openai_snap["input_cost_per_million"]) > Decimal("0")
    assert Decimal(openai_snap["output_cost_per_million"]) > Decimal("0")
    assert openai_snap["effective_date"] == "2026-11-10"

    # 3. Preserved on ExecutionRun
    session_factory = setup_budget_env["session_factory"]
    pv_id = setup_budget_env["prompt_version_id"]
    snp_id = setup_budget_env["snapshot_id"]

    async with session_factory() as session:
        exec_svc = ExecutionService(session)
        run = await exec_svc.create_execution_run(
            ExecutionRunCreate(
                prompt_version_id=pv_id,
                snapshot_id=snp_id,
                provider="openai",
                model="gpt-4o-mini",
            )
        )
        assert run.execution_config.get("pricing_snapshot") is not None
        saved_snap = run.execution_config["pricing_snapshot"]
        assert saved_snap["model"] == "gpt-4o-mini"
        assert saved_snap["is_simulated_cost"] is False
