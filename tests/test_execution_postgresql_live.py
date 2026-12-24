"""Live integration, trigger immutability, and concurrency tests for Execution persistence on real PostgreSQL 15+."""

import asyncio
import os
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.assertion.exceptions import DuplicateAssertionError
from app.core.exceptions import BudgetExceededError, ExecutionImmutabilityViolationError
from app.core.provider.http_client import AttemptTelemetry
from app.core.provider.mock_adapter import MockProviderAdapter, MockRule
from app.db.models.execution import ExecutionRun
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.execution import (
    AssertionResultCreate,
    CostRecordRequest,
    ExecutionCaseResultCreate,
    ExecutionCaseResultUpdate,
    ExecutionRunCreate,
    ExecutionRunTransitionRequest,
    ProviderAttemptCreate,
)
from app.schemas.prompt import (
    MessageTemplate,
    PromptFamilyCreate,
    PromptVersionCreate,
    VariableDefinition,
    VariableType,
)
from app.services.assertion_service import AssertionService
from app.services.dataset_service import DatasetService
from app.services.execution_runner_service import ExecutionRunnerService
from app.services.execution_service import ExecutionService
from app.services.prompt_service import PromptService
from app.services.provider_service import ProviderAdapterFactory, ProviderService

PG_TEST_URL = os.environ.get(
    "POSTGRES_TEST_URL",
    "postgresql+asyncpg://hardik@127.0.0.1:5432/evalforge_prompt_test_p04",
)


async def check_pg_available() -> bool:
    try:
        import asyncpg

        conn = await asyncpg.connect(
            "postgresql://hardik@127.0.0.1:5432/evalforge_prompt_test_p04", timeout=1.0
        )
        await conn.close()
        return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def pg_session() -> AsyncSession:
    """Provide an async session connected to the live PostgreSQL test database."""
    if not await check_pg_available():
        pytest.skip("PostgreSQL test instance is not reachable in current environment.")

    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        await session.execute(
            text(
                "TRUNCATE execution_events, assertion_results, provider_attempts, "
                "execution_case_results, execution_runs, suite_snapshots, test_suite_cases, "
                "test_suites, test_cases, prompt_versions, prompt_families CASCADE;"
            )
        )
        await session.commit()
        yield session
    await engine.dispose()


@pytest.mark.anyio
async def test_pg_execution_triggers_exist(pg_session: AsyncSession):
    """Verify PostgreSQL information_schema contains the execution persistence triggers."""
    res = await pg_session.execute(
        text(
            "SELECT trigger_name, event_manipulation, event_object_table "
            "FROM information_schema.triggers "
            "WHERE event_object_table IN ('execution_runs', 'prompt_versions', 'suite_snapshots');"
        )
    )
    triggers = res.fetchall()
    trigger_names = [t[0] for t in triggers]

    assert "trg_execution_runs_terminal_update" in trigger_names
    assert "trg_prompt_versions_execution_delete" in trigger_names
    assert "trg_suite_snapshots_execution_delete" in trigger_names


@pytest.mark.anyio
async def test_pg_terminal_execution_update_rejection(pg_session: AsyncSession):
    """Verify PostgreSQL trigger rejects direct SQL UPDATE on terminal execution runs."""
    prompt_svc = PromptService(pg_session)
    dataset_svc = DatasetService(pg_session)
    exec_svc = ExecutionService(pg_session)

    # 1. Create prompt and publish
    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="PG Exec Family", slug="pg-exec-family")
    )
    v1 = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="Hello {{x}}")],
            variable_definitions=[
                VariableDefinition(name="x", type=VariableType.STRING, required=True)
            ],
        ),
    )
    pub = await prompt_svc.publish_prompt_version(family.id, v1.version_number)

    # 2. Create suite and snapshot
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="PG Exec Suite"))
    case = await dataset_svc.create_test_case(
        TestCaseCreate(name="PG Case", input_variables={"x": "val"})
    )
    await dataset_svc.add_case_to_suite(suite.id, case.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    # 3. Create execution run and transition to COMPLETED
    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=pub.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
        )
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="COMPLETED")
    )

    # 4. Direct SQL UPDATE must fail with IMMUTABILITY_VIOLATION
    with pytest.raises(DBAPIError) as exc_info:
        await pg_session.execute(
            text("UPDATE execution_runs SET model = 'tampered-model' WHERE id = :run_id"),
            {"run_id": run.id},
        )
        await pg_session.commit()

    err_msg = str(exc_info.value)
    assert "IMMUTABILITY_VIOLATION" in err_msg


@pytest.mark.anyio
async def test_pg_delete_referenced_prompt_version_rejection(pg_session: AsyncSession):
    """Verify PostgreSQL rejects deleting prompt version referenced by an execution run."""
    prompt_svc = PromptService(pg_session)
    dataset_svc = DatasetService(pg_session)
    exec_svc = ExecutionService(pg_session)

    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="PG Exec Fam 2", slug="pg-exec-fam-2")
    )
    v1 = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="Hello {{y}}")],
            variable_definitions=[
                VariableDefinition(name="y", type=VariableType.STRING, required=True)
            ],
        ),
    )
    pub = await prompt_svc.publish_prompt_version(family.id, v1.version_number)

    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="PG Exec Suite 2"))
    case = await dataset_svc.create_test_case(
        TestCaseCreate(name="PG Case 2", input_variables={"y": "val2"})
    )
    await dataset_svc.add_case_to_suite(suite.id, case.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=pub.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
        )
    )

    # Attempt raw SQL DELETE on prompt_version
    with pytest.raises(DBAPIError) as exc_info:
        await pg_session.execute(
            text("DELETE FROM prompt_versions WHERE id = :ver_id"),
            {"ver_id": pub.id},
        )
        await pg_session.commit()

    err_msg = str(exc_info.value)
    assert "IMMUTABILITY_VIOLATION" in err_msg or "violates foreign key constraint" in err_msg


@pytest.mark.anyio
async def test_pg_delete_referenced_snapshot_rejection(pg_session: AsyncSession):
    """Verify PostgreSQL rejects deleting suite snapshot referenced by an execution run."""
    prompt_svc = PromptService(pg_session)
    dataset_svc = DatasetService(pg_session)
    exec_svc = ExecutionService(pg_session)

    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="PG Exec Fam 3", slug="pg-exec-fam-3")
    )
    v1 = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="Hello {{z}}")],
            variable_definitions=[
                VariableDefinition(name="z", type=VariableType.STRING, required=True)
            ],
        ),
    )
    pub = await prompt_svc.publish_prompt_version(family.id, v1.version_number)

    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="PG Exec Suite 3"))
    case = await dataset_svc.create_test_case(
        TestCaseCreate(name="PG Case 3", input_variables={"z": "val3"})
    )
    await dataset_svc.add_case_to_suite(suite.id, case.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=pub.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
        )
    )

    with pytest.raises(DBAPIError) as exc_info:
        await pg_session.execute(
            text("DELETE FROM suite_snapshots WHERE id = :snp_id"),
            {"snp_id": snapshot.id},
        )
        await pg_session.commit()

    err_msg = str(exc_info.value)
    assert "IMMUTABILITY_VIOLATION" in err_msg or "violates foreign key constraint" in err_msg


@pytest.mark.anyio
async def test_pg_exact_decimal_accounting_and_cost_recording(pg_session: AsyncSession):
    """Verify exact Numeric(10, 6) budget and token accounting in live PostgreSQL."""
    prompt_svc = PromptService(pg_session)
    dataset_svc = DatasetService(pg_session)
    exec_svc = ExecutionService(pg_session)

    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="PG Budget Family", slug="pg-budget-fam")
    )
    v1 = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="Cost test {{v}}")],
            variable_definitions=[
                VariableDefinition(name="v", type=VariableType.STRING, required=True)
            ],
        ),
    )
    pub = await prompt_svc.publish_prompt_version(family.id, v1.version_number)

    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="PG Budget Suite"))
    case = await dataset_svc.create_test_case(
        TestCaseCreate(name="PG Case", input_variables={"v": "data"})
    )
    await dataset_svc.add_case_to_suite(suite.id, case.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=pub.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            max_budget_usd=Decimal("1.000000"),
        )
    )

    # 1. Micro-cent reservations
    await exec_svc.reserve_budget(run.id, Decimal("0.000001"))
    await exec_svc.reserve_budget(run.id, Decimal("0.249999"))
    refreshed = await exec_svc.get_execution_run(run.id)
    assert refreshed.reserved_budget_usd == Decimal("0.250000")

    # 2. Exceeding max_budget_usd raises BudgetExceededError
    with pytest.raises(BudgetExceededError):
        await exec_svc.reserve_budget(run.id, Decimal("0.750001"))

    # 3. Record cost
    await exec_svc.record_cost(
        run.id,
        CostRecordRequest(
            actual_cost_usd=Decimal("0.123456"),
            released_reservation_usd=Decimal("0.200000"),
            input_tokens=100,
            output_tokens=50,
        ),
    )
    final_run = await exec_svc.get_execution_run(run.id)
    assert final_run.actual_cost_usd == Decimal("0.123456")
    assert final_run.reserved_budget_usd == Decimal("0.050000")
    assert final_run.total_input_tokens == 100
    assert final_run.total_output_tokens == 50
    assert final_run.total_tokens == 150


@pytest.mark.anyio
async def test_pg_concurrent_budget_reservations():
    """Verify atomic race conditions in PostgreSQL when two sessions compete for remaining budget."""
    if not await check_pg_available():
        pytest.skip("PostgreSQL test instance is not reachable in current environment.")

    engine = create_async_engine(PG_TEST_URL)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    run_id = None
    async with session_factory() as session:
        await session.execute(
            text(
                "TRUNCATE execution_events, assertion_results, provider_attempts, "
                "execution_case_results, execution_runs, suite_snapshots, test_suite_cases, "
                "test_suites, test_cases, prompt_versions, prompt_families CASCADE;"
            )
        )
        await session.commit()

        prompt_svc = PromptService(session)
        dataset_svc = DatasetService(session)
        exec_svc = ExecutionService(session)

        family = await prompt_svc.create_prompt_family(
            PromptFamilyCreate(name="Race Fam", slug="race-fam")
        )
        v1 = await prompt_svc.create_prompt_version(
            family.id,
            PromptVersionCreate(
                version_number="1.0.0",
                messages=[MessageTemplate(role="user", template="Race {{r}}")],
                variable_definitions=[
                    VariableDefinition(name="r", type=VariableType.STRING, required=True)
                ],
            ),
        )
        pub = await prompt_svc.publish_prompt_version(family.id, v1.version_number)
        suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Race Suite"))
        case = await dataset_svc.create_test_case(
            TestCaseCreate(name="Race Case", input_variables={"r": "val"})
        )
        await dataset_svc.add_case_to_suite(suite.id, case.id)
        snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

        run = await exec_svc.create_execution_run(
            ExecutionRunCreate(
                prompt_version_id=pub.id,
                snapshot_id=snapshot.id,
                provider="openai",
                model="gpt-4o",
                max_budget_usd=Decimal("1.000000"),
            )
        )
        run_id = run.id

    # Now launch two separate concurrent sessions, each attempting to reserve $0.60
    # Combined $1.20 > max $1.00. Exactly one must succeed and one must raise BudgetExceededError.
    async def try_reserve():
        async with session_factory() as sess:
            service = ExecutionService(sess)
            return await service.reserve_budget(run_id, Decimal("0.600000"))

    results = await asyncio.gather(try_reserve(), try_reserve(), return_exceptions=True)

    successes = [r for r in results if isinstance(r, ExecutionRun)]
    failures = [r for r in results if isinstance(r, BudgetExceededError)]

    assert len(successes) == 1, f"Expected exactly 1 successful reservation, got {len(successes)}"
    assert len(failures) == 1, f"Expected exactly 1 BudgetExceededError, got {len(failures)}"

    # Check final state in DB
    async with session_factory() as sess:
        service = ExecutionService(sess)
        final_run = await service.get_execution_run(run_id)
        assert final_run.reserved_budget_usd == Decimal("0.600000")

    await engine.dispose()


@pytest.mark.anyio
async def test_pg_full_execution_hierarchy_and_lifecycle(pg_session: AsyncSession):
    """Verify full end-to-end execution persistence hierarchy on PostgreSQL."""
    prompt_svc = PromptService(pg_session)
    dataset_svc = DatasetService(pg_session)
    exec_svc = ExecutionService(pg_session)

    # 1. Setup Prompt & Snapshot
    fam = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="Full PG Family", slug="full-pg-family")
    )
    v1 = await prompt_svc.create_prompt_version(
        fam.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="Translate: {{word}}")],
            variable_definitions=[
                VariableDefinition(name="word", type=VariableType.STRING, required=True)
            ],
        ),
    )
    pub = await prompt_svc.publish_prompt_version(fam.id, v1.version_number)
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Full PG Suite"))
    case = await dataset_svc.create_test_case(
        TestCaseCreate(name="Word Case", input_variables={"word": "world"})
    )
    await dataset_svc.add_case_to_suite(suite.id, case.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    # 2. Execution Run
    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=pub.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            max_budget_usd=Decimal("2.000000"),
        )
    )
    assert run.status == "QUEUED"

    # 3. Transition to RUNNING
    run = await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )
    assert run.status == "RUNNING"
    assert run.started_at is not None

    # 4. Case Result
    case_source_id = snapshot.snapshot_content["cases"][0]["case_id"]
    cr = await exec_svc.create_case_result(
        run.id,
        ExecutionCaseResultCreate(
            test_case_source_id=case_source_id,
            case_order=0,
            rendered_prompt=[{"role": "user", "content": "Translate: world"}],
            status="SUCCESS",
            response_content="monde",
            input_tokens=20,
            output_tokens=10,
            latency_ms=180,
            actual_cost_usd=Decimal("0.000200"),
        ),
    )
    assert cr.id.startswith("ecr_")

    # 5. Provider Attempt
    att = await exec_svc.create_provider_attempt(
        cr.id,
        ProviderAttemptCreate(
            provider="openai",
            model="gpt-4o",
            attempt_number=1,
            status="SUCCESS",
            http_status=200,
            latency_ms=180,
            input_tokens=20,
            output_tokens=10,
            actual_cost_usd=Decimal("0.000200"),
        ),
    )
    assert att.id.startswith("att_")

    # 6. Assertion Result
    asr = await exec_svc.create_assertion_result(
        cr.id,
        AssertionResultCreate(
            assertion_type="EXACT_MATCH",
            assertion_specification={"expected": "monde"},
            status="PASSED",
            score=1.0,
            actual_value="monde",
        ),
    )
    assert asr.id.startswith("asr_")

    # 7. Record Cost
    await exec_svc.record_cost(
        run.id,
        CostRecordRequest(
            actual_cost_usd=Decimal("0.000200"),
            released_reservation_usd=Decimal("0.000000"),
            input_tokens=20,
            output_tokens=10,
        ),
    )

    # 8. Complete Run
    completed_run = await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="COMPLETED")
    )
    assert completed_run.status == "COMPLETED"
    assert completed_run.completed_at is not None
    assert completed_run.actual_cost_usd == Decimal("0.000200")
    assert completed_run.total_tokens == 30


@pytest.mark.skipif(
    not asyncio.run(check_pg_available()),
    reason="PostgreSQL not running or not reachable",
)
@pytest.mark.anyio
async def test_pg_provider_service_attempt_telemetry_recording(pg_session: AsyncSession):
    """Test ProviderService telemetry persistence, secret redaction, and accurate token costing on real PostgreSQL 18.3."""
    prompt_svc = PromptService(pg_session)
    dataset_svc = DatasetService(pg_session)
    exec_svc = ExecutionService(pg_session)
    provider_svc = ProviderService(pg_session)

    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="PG Telemetry Fam", slug="pg-telemetry-fam")
    )
    v1 = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="Hello {{name}}")],
            variable_definitions=[
                VariableDefinition(name="name", type=VariableType.STRING, required=True)
            ],
        ),
    )
    published = await prompt_svc.publish_prompt_version(family.id, v1.version_number)
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="PG Tel Suite"))
    case = await dataset_svc.create_test_case(
        TestCaseCreate(name="PG Tel Case", input_variables={"name": "Bob"})
    )
    await dataset_svc.add_case_to_suite(suite.id, case.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            concurrency_limit=1,
            max_budget_usd=Decimal("5.000000"),
        )
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )
    case_source_id = snapshot.snapshot_content["cases"][0]["case_id"]
    cr = await exec_svc.create_case_result(
        run.id,
        ExecutionCaseResultCreate(
            test_case_source_id=case_source_id,
            case_order=0,
            rendered_prompt=[{"role": "user", "content": "Hello Bob"}],
            status="RUNNING",
        ),
    )

    now = datetime.now(UTC)
    telemetry = AttemptTelemetry(
        attempt_number=1,
        started_at=now,
        completed_at=now,
        latency_ms=250,
        status="SUCCESS",
        http_status=200,
        input_tokens=100,
        output_tokens=50,
        provider_request_id="req-pg-12345",
        request_fingerprint="f" * 64,
        response_preview="Response from GPT-4o with api_key sk-ant-api03-abcdefg",
        request_payload_preview={"messages": [{"role": "user", "content": "Hello"}]},
    )

    persisted = await provider_svc.record_attempt_telemetry(
        case_result_id=cr.id,
        provider="openai",
        model="gpt-4o",
        telemetry=telemetry,
    )

    assert persisted.id.startswith("att_")
    assert persisted.execution_case_result_id == cr.id
    assert persisted.status == "SUCCESS"
    assert persisted.latency_ms == 250
    assert persisted.input_tokens == 100
    assert persisted.output_tokens == 50
    assert persisted.total_tokens == 150
    assert persisted.retryable is False
    assert persisted.ambiguous_outcome is False
    # gpt-4o pricing: 100 * 2.50 / 1M + 50 * 10.00 / 1M = 0.00025 + 0.00050 = 0.000750
    assert persisted.actual_cost_usd == Decimal("0.000750")
    assert persisted.provider_request_id == "req-pg-12345"


@pytest.mark.skipif(
    not asyncio.run(check_pg_available()),
    reason="PostgreSQL not running or not reachable",
)
@pytest.mark.anyio
async def test_pg_assertion_service_evaluation_and_persistence(pg_session: AsyncSession):
    """Test AssertionService and AssertionEngine evaluation and persistence on live PostgreSQL 18.3."""
    prompt_svc = PromptService(pg_session)
    dataset_svc = DatasetService(pg_session)
    exec_svc = ExecutionService(pg_session)
    assertion_svc = AssertionService(pg_session)

    # 1. Setup Prompt
    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="PG Assert Fam", slug="pg-assert-fam")
    )
    v1 = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="Evaluate {{user}}")],
            variable_definitions=[
                VariableDefinition(name="user", type=VariableType.STRING, required=True)
            ],
        ),
    )
    published = await prompt_svc.publish_prompt_version(family.id, v1.version_number)

    # 2. Setup Dataset
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="PG Assert Suite"))
    case = await dataset_svc.create_test_case(
        TestCaseCreate(name="PG Assert Case", input_variables={"user": "usr_99"})
    )
    await dataset_svc.add_case_to_suite(suite.id, case.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    # 3. Setup Execution
    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            concurrency_limit=1,
            max_budget_usd=Decimal("5.000000"),
        )
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )

    case_source_id = snapshot.snapshot_content["cases"][0]["case_id"]
    cr = await exec_svc.create_case_result(
        run.id,
        ExecutionCaseResultCreate(
            test_case_source_id=case_source_id,
            case_order=0,
            rendered_prompt=[{"role": "user", "content": "Evaluate usr_99"}],
            status="RUNNING",
        ),
    )
    cr = await exec_svc.update_case_result(
        cr.id,
        ExecutionCaseResultUpdate(
            status="SUCCESS",
            response_content='{"user_id": "usr_99", "score": 95.5, "status": "active", "key": "sk-ant-api03-secret123"}',
        ),
    )

    # 4. Evaluate and persist assertions
    specs = [
        {"name": "valid_json", "assertion_type": "json_validity"},
        {
            "name": "has_keys",
            "assertion_type": "required_keys",
            "keys": ["user_id", "score"],
            "depends_on": "valid_json",
        },
        {
            "name": "score_check",
            "assertion_type": "numeric_tolerance",
            "expected": 95.0,
            "tolerance": 1.0,
            "json_path": "score",
        },
    ]

    persisted = await assertion_svc.evaluate_and_persist_case_assertions(cr.id, specs)

    assert len(persisted) == 3
    assert all(asr.id.startswith("asr_") for asr in persisted)
    assert persisted[0].assertion_type == "json_validity"
    assert persisted[0].status == "PASSED"
    assert persisted[1].assertion_type == "required_keys"
    assert persisted[1].status == "PASSED"
    assert persisted[2].assertion_type == "numeric_tolerance"
    assert persisted[2].status == "PASSED"

    # 5. Verify query
    persisted_list = await assertion_svc.list_case_assertions(cr.id)
    assert len(persisted_list) == 3

    # 6. Verify duplicate prevention
    with pytest.raises(DuplicateAssertionError):
        await assertion_svc.evaluate_and_persist_case_assertions(cr.id, specs)

    # 7. Verify terminal immutability
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="COMPLETED")
    )
    with pytest.raises(ExecutionImmutabilityViolationError):
        await assertion_svc.evaluate_and_persist_case_assertions(cr.id, specs, allow_overwrite=True)


@pytest.mark.anyio
async def test_pg_execution_runner_end_to_end(pg_session: AsyncSession):
    """Verify complete end-to-end execution runner orchestration on live PostgreSQL 15+."""
    prompt_svc = PromptService(pg_session)
    dataset_svc = DatasetService(pg_session)
    exec_svc = ExecutionService(pg_session)

    # 1. Create and publish prompt version on real PostgreSQL
    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="PG Runner Family", slug="pg-runner-fam")
    )
    ver = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[
                MessageTemplate(role="system", template="You are a JSON assistant."),
                MessageTemplate(
                    role="user",
                    template="Generate profile for {{ username }} with score {{ score }}",
                ),
            ],
            variable_definitions=[
                VariableDefinition(name="username", type=VariableType.STRING, required=True),
                VariableDefinition(name="score", type=VariableType.NUMBER, required=True),
            ],
        ),
    )
    published = await prompt_svc.publish_prompt_version(family.id, ver.version_number)

    # 2. Create test suite and cases on real PostgreSQL
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="PG Runner Suite"))

    case1 = await dataset_svc.create_test_case(
        TestCaseCreate(
            name="Alice Profile",
            input_variables={"username": "alice", "score": 98.5},
            expected_outcomes={
                "assertions": [
                    {"name": "valid_json", "assertion_type": "json_validity"},
                    {
                        "name": "check_keys",
                        "assertion_type": "required_keys",
                        "keys": ["user", "active"],
                    },
                    {"name": "check_user", "assertion_type": "contains", "substring": "alice"},
                ]
            },
        )
    )
    case2 = await dataset_svc.create_test_case(
        TestCaseCreate(
            name="Bob Profile",
            input_variables={"username": "bob", "score": 85.0},
            expected_outcomes={
                "assertions": [
                    {"name": "valid_json", "assertion_type": "json_validity"},
                    {
                        "name": "check_keys",
                        "assertion_type": "required_keys",
                        "keys": ["user", "active"],
                    },
                    {"name": "check_user", "assertion_type": "contains", "substring": "bob"},
                ]
            },
        )
    )

    await dataset_svc.add_case_to_suite(suite.id, case1.id)
    await dataset_svc.add_case_to_suite(suite.id, case2.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    # 3. Create ExecutionRun
    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
            execution_config={"max_concurrency": 2},
            max_budget_usd=Decimal("5.000000"),
        )
    )

    # 4. Configure Mock Adapter returning valid JSON payloads
    rules = [
        MockRule(
            match_text="alice",
            response_text='{"user": "alice", "active": true, "score": 98.5}',
            input_tokens=20,
            output_tokens=15,
            latency_ms=25,
        ),
        MockRule(
            match_text="bob",
            response_text='{"user": "bob", "active": true, "score": 85.0}',
            input_tokens=18,
            output_tokens=15,
            latency_ms=30,
        ),
    ]
    mock_adapter = MockProviderAdapter(rules=rules)
    custom_factory = ProviderAdapterFactory()
    custom_factory.register("mock", lambda cfg: mock_adapter)

    # 5. Execute Run with ExecutionRunnerService
    runner = ExecutionRunnerService(session=pg_session, provider_factory=custom_factory)
    completed_run = await runner.execute_run(run.id)

    # 6. Verify ExecutionRun terminal state on PostgreSQL
    assert completed_run.status == "COMPLETED"
    assert completed_run.completed_at is not None
    assert completed_run.failure_code is None
    assert completed_run.total_input_tokens == 38
    assert completed_run.total_output_tokens == 30
    assert completed_run.total_tokens == 68

    # 7. Verify Case Results on PostgreSQL
    case_results = await exec_svc.list_case_results(run.id)
    assert len(case_results) == 2
    for cr in case_results:
        assert cr.status == "SUCCESS"
        assert cr.failure_code is None
        assert cr.response_content is not None
        assert cr.input_tokens > 0
        assert cr.output_tokens > 0

        # Verify Assertions persisted on PostgreSQL
        assts = await exec_svc.list_assertion_results(cr.id)
        assert len(assts) == 3
        assert all(a.status == "PASSED" for a in assts)

        # Verify Provider Attempts persisted on PostgreSQL
        attempts = await exec_svc.list_provider_attempts(cr.id)
        assert len(attempts) == 1
        assert attempts[0].status == "SUCCESS"

    # 8. Verify Execution Events persisted on PostgreSQL
    events = await exec_svc.list_execution_events(run.id)
    event_types = [e.event_type for e in events]
    assert "RUN_QUEUED" in event_types
    assert "STATE_RUNNING" in event_types
    assert "STATE_COMPLETED" in event_types
    assert "RUN_COMPLETED" in event_types

    # 9. Verify Analytical Summary on PostgreSQL
    summary = await runner.get_execution_summary(run.id)
    assert summary["status"] == "COMPLETED"
    assert summary["case_metrics"]["total_cases"] == 2
    assert summary["case_metrics"]["passed"] == 2
    assert summary["case_metrics"]["failed"] == 0
    assert summary["case_metrics"]["pass_rate_pct"] == 100.0
    assert summary["token_metrics"]["total_tokens"] == 68
    assert summary["assertion_metrics"]["total_assertions_evaluated"] == 6
    assert summary["assertion_metrics"]["passed"] == 6
    assert summary["provider_attempt_metrics"]["total_attempts"] == 2


@pytest.mark.anyio
async def test_pg_execution_api_idempotency_and_cancellation(pg_session: AsyncSession):
    """Verify JSON idempotency query and cooperative cancellation on real PostgreSQL 18.3."""
    prompt_svc = PromptService(pg_session)
    dataset_svc = DatasetService(pg_session)
    exec_svc = ExecutionService(pg_session)

    # 1. Setup prompt & snapshot
    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="PG Idemp Family", slug="pg-idemp-family")
    )
    v1 = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="Hello {{name}}")],
            variable_definitions=[
                VariableDefinition(name="name", type=VariableType.STRING, required=True)
            ],
        ),
    )
    await prompt_svc.publish_prompt_version(family.id, "1.0.0")

    suite = await dataset_svc.create_test_suite(
        TestSuiteCreate(name="PG Idemp Suite", description="Suite for PG Idemp")
    )
    case_item = await dataset_svc.create_test_case(
        TestCaseCreate(
            name="Case 1",
            input_variables={"name": "Postgres"},
            expected_outcomes={"greeting": "Hello Postgres"},
        )
    )
    await dataset_svc.add_case_to_suite(suite.id, case_item.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    # 2. Create execution run with idempotency key
    idemp_key = "pg-idemp-key-999"
    run_req = ExecutionRunCreate(
        prompt_version_id=v1.id,
        snapshot_id=snapshot.id,
        provider="mock",
        model="mock-model",
        execution_config={"temperature": 0.0},
        assertion_config={},
        max_budget_usd=Decimal("1.500000"),
        idempotency_key=idemp_key,
    )
    created_run = await exec_svc.create_execution_run(run_req)
    assert created_run.idempotency_key == idemp_key

    # 3. Query by idempotency key using native PostgreSQL JSON extraction
    found_run = await exec_svc.get_execution_run_by_idempotency_key(idemp_key)
    assert found_run is not None
    assert found_run.id == created_run.id
    assert found_run.status == "QUEUED"

    # 4. Verify idempotency payload matching
    is_valid_match = exec_svc.validate_idempotency_payload(found_run, run_req)
    assert is_valid_match is True

    # Conflicting payload
    conflicting_req = ExecutionRunCreate(
        prompt_version_id=v1.id,
        snapshot_id=snapshot.id,
        provider="mock",
        model="mock-model",
        execution_config={"temperature": 0.8},  # Changed!
        assertion_config={},
        max_budget_usd=Decimal("1.500000"),
        idempotency_key=idemp_key,
    )
    is_conflict_match = exec_svc.validate_idempotency_payload(found_run, conflicting_req)
    assert is_conflict_match is False

    # 5. Cooperative cancellation on PostgreSQL
    cancelled_run = await exec_svc.cancel_execution(created_run.id)
    assert cancelled_run.status == "CANCELLED"
    assert cancelled_run.failure_code == "USER_CANCELLED"


@pytest.mark.anyio
async def test_pg_concurrent_idempotency_unique_constraint_enforcement(pg_session: AsyncSession):
    """Verify live PostgreSQL rejects duplicate idempotency_key claims with IntegrityError."""
    prompt_svc = PromptService(pg_session)
    dataset_svc = DatasetService(pg_session)
    exec_svc = ExecutionService(pg_session)

    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="PG Idemp Family", slug="pg-idemp-unique")
    )
    v1 = await prompt_svc.create_prompt_version(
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
    await prompt_svc.publish_prompt_version(family.id, v1.version_number)

    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="PG Idemp Suite"))
    tc = await dataset_svc.create_test_case(
        TestCaseCreate(name="Case 1", input_variables={"name": "Alice"})
    )
    await dataset_svc.add_case_to_suite(suite.id, tc.id)
    snapshot = await dataset_svc.create_snapshot(suite.id)

    idemp_key = "pg-unique-claim-key-888"
    run_req = ExecutionRunCreate(
        prompt_version_id=v1.id,
        snapshot_id=snapshot.id,
        provider="mock",
        model="mock-model",
        execution_config={"temperature": 0.0},
        idempotency_key=idemp_key,
    )

    # 1. First insert claims the key successfully
    run_1 = await exec_svc.create_execution_run(run_req)
    assert run_1.idempotency_key == idemp_key

    # 2. Second insert with same idempotency key fails at DB level with unique violation
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        await exec_svc.create_execution_run(run_req)

    await pg_session.rollback()

    # 3. Post-rollback, query finds the original run and validates payload
    existing = await exec_svc.get_execution_run_by_idempotency_key(idemp_key)
    assert existing is not None
    assert existing.id == run_1.id
    assert exec_svc.validate_idempotency_payload(existing, run_req) is True

    # 4. Verify exactly ONE run exists in PostgreSQL table
    stmt = select(ExecutionRun).where(ExecutionRun.idempotency_key == idemp_key)
    res = await pg_session.execute(stmt)
    persisted = res.scalars().all()
    assert len(persisted) == 1
