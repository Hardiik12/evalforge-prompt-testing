"""End-to-end tests for ExecutionRunnerService: case orchestration, retries, assertions, concurrency, and budgeting."""

import asyncio
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    ExecutionImmutabilityViolationError,
    ExecutionVerificationError,
    PromptNotExecutableError,
)
from app.core.provider.mock_adapter import MockProviderAdapter, MockRule
from app.db.models.execution import ExecutionRun
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.execution import (
    ExecutionRunCreate,
    ExecutionRunTransitionRequest,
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


@pytest.fixture
async def setup_prompt_and_suite(db_session: AsyncSession):
    """Fixture providing published prompt version and 3-case frozen suite snapshot."""
    prompt_svc = PromptService(db_session)
    dataset_svc = DatasetService(db_session)

    # 1. Prompt
    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="E2E Prompt", slug="e2e-prompt")
    )
    v1 = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[
                MessageTemplate(role="system", template="You are a translation assistant."),
                MessageTemplate(role="user", template="Translate '{{ word }}' into French."),
            ],
            variable_definitions=[
                VariableDefinition(name="word", type=VariableType.STRING, required=True),
            ],
        ),
    )
    published = await prompt_svc.publish_prompt_version(family.id, v1.version_number)

    # 2. Test Suite & Cases
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="E2E Translation Suite"))

    case1 = await dataset_svc.create_test_case(
        TestCaseCreate(
            name="Translate Apple",
            input_variables={"word": "apple"},
            expected_outcomes={
                "assertions": [
                    {"name": "check_pomme", "assertion_type": "contains", "substring": "pomme"}
                ]
            },
        )
    )
    case2 = await dataset_svc.create_test_case(
        TestCaseCreate(
            name="Translate Banana",
            input_variables={"word": "banana"},
            expected_outcomes={
                "assertions": [
                    {"name": "check_banane", "assertion_type": "contains", "substring": "banane"}
                ]
            },
        )
    )
    case3 = await dataset_svc.create_test_case(
        TestCaseCreate(
            name="Translate Cat",
            input_variables={"word": "cat"},
            expected_outcomes={
                "assertions": [
                    {"name": "check_chat", "assertion_type": "contains", "substring": "chat"}
                ]
            },
        )
    )

    await dataset_svc.add_case_to_suite(suite.id, case1.id)
    await dataset_svc.add_case_to_suite(suite.id, case2.id)
    await dataset_svc.add_case_to_suite(suite.id, case3.id)

    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    return published, snapshot


@pytest.mark.anyio
async def test_runner_multi_case_success_end_to_end(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify clean 3-case execution run with mock provider and passing assertions."""
    published, snapshot = setup_prompt_and_suite
    exec_svc = ExecutionService(db_session)

    # Setup mock provider with matching rules
    rules = [
        MockRule(
            match_text="apple",
            response_text="La traduction est pomme.",
            input_tokens=15,
            output_tokens=6,
        ),
        MockRule(
            match_text="banana",
            response_text="La traduction est banane.",
            input_tokens=15,
            output_tokens=6,
        ),
        MockRule(
            match_text="cat",
            response_text="La traduction est chat.",
            input_tokens=14,
            output_tokens=5,
        ),
    ]
    mock_adapter = MockProviderAdapter(rules=rules)
    custom_factory = ProviderAdapterFactory()
    custom_factory.register("mock", lambda cfg: mock_adapter)

    runner = ExecutionRunnerService(
        session=db_session,
        provider_factory=custom_factory,
    )

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
            execution_config={"max_concurrency": 2, "temperature": 0.0},
            max_budget_usd=Decimal("5.000000"),
        )
    )

    # Execute
    completed_run = await runner.execute_run(run.id)

    # Assert run level outcomes
    assert completed_run.status == "COMPLETED"
    assert completed_run.completed_at is not None
    assert completed_run.failure_code is None
    assert completed_run.total_input_tokens == 44
    assert completed_run.total_output_tokens == 17
    assert completed_run.total_tokens == 61

    # Assert case level outcomes
    case_results = await exec_svc.list_case_results(run.id)
    assert len(case_results) == 3
    for cr in case_results:
        assert cr.status == "SUCCESS"
        assert cr.failure_code is None
        assert cr.response_content is not None
        assert cr.input_tokens > 0
        assert cr.output_tokens > 0

        # Assertions
        assts = await exec_svc.list_assertion_results(cr.id)
        assert len(assts) == 1
        assert assts[0].status == "PASSED"

        # Provider Attempts
        attempts = await exec_svc.list_provider_attempts(cr.id)
        assert len(attempts) == 1
        assert attempts[0].status == "SUCCESS"
        assert attempts[0].attempt_number == 1

    # Assert summary
    summary = await runner.get_execution_summary(run.id)
    assert summary["status"] == "COMPLETED"
    assert summary["case_metrics"]["total_cases"] == 3
    assert summary["case_metrics"]["passed"] == 3
    assert summary["case_metrics"]["failed"] == 0
    assert summary["case_metrics"]["pass_rate_pct"] == 100.0
    assert summary["assertion_metrics"]["total_assertions_evaluated"] == 3
    assert summary["assertion_metrics"]["passed"] == 3
    assert summary["provider_attempt_metrics"]["total_attempts"] == 3
    assert summary["provider_attempt_metrics"]["initial_attempts"] == 3


@pytest.mark.anyio
async def test_runner_assertion_failure_transitions_to_completed_with_failures(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify run reaches COMPLETED_WITH_FAILURES when an assertion fails."""
    published, snapshot = setup_prompt_and_suite
    exec_svc = ExecutionService(db_session)

    # Mock provider generates incorrect translation for cat
    rules = [
        MockRule(match_text="apple", response_text="pomme"),
        MockRule(match_text="banana", response_text="banane"),
        MockRule(match_text="cat", response_text="chien"),  # Dog instead of cat!
    ]
    mock_adapter = MockProviderAdapter(rules=rules)
    custom_factory = ProviderAdapterFactory()
    custom_factory.register("mock", lambda cfg: mock_adapter)

    runner = ExecutionRunnerService(
        session=db_session,
        provider_factory=custom_factory,
    )

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
        )
    )

    completed_run = await runner.execute_run(run.id)

    assert completed_run.status == "COMPLETED_WITH_FAILURES"
    assert completed_run.failure_code == "CASES_FAILED"
    assert "1 of 3 test cases failed" in (completed_run.failure_summary or "")

    case_results = await exec_svc.list_case_results(run.id)
    assert len(case_results) == 3

    # Cases 0 and 1 passed
    assert case_results[0].status == "SUCCESS"
    assert case_results[1].status == "SUCCESS"

    # Case 2 failed assertion
    assert case_results[2].status == "FAILED"
    assert case_results[2].failure_code == "ASSERTION_FAILED"
    assert "check_chat" in (case_results[2].failure_summary or "")

    summary = await runner.get_execution_summary(run.id)
    assert summary["case_metrics"]["passed"] == 2
    assert summary["case_metrics"]["failed"] == 1
    assert summary["assertion_metrics"]["failed"] == 1
    assert summary["assertion_metrics"]["failure_breakdown_by_evaluator"].get("contains") == 1


@pytest.mark.anyio
async def test_runner_prompt_rendering_error_isolated_to_case(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify rendering failure on a malformed case does not crash other cases."""
    published, _ = setup_prompt_and_suite
    dataset_svc = DatasetService(db_session)
    exec_svc = ExecutionService(db_session)

    # Create suite with 1 valid case and 1 case with invalid variable type
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Render Error Suite"))
    good_case = await dataset_svc.create_test_case(
        TestCaseCreate(name="Good Case", input_variables={"word": "grape"})
    )
    bad_case = await dataset_svc.create_test_case(
        TestCaseCreate(name="Bad Type Case", input_variables={"word": 12345})
    )
    await dataset_svc.add_case_to_suite(suite.id, good_case.id)
    await dataset_svc.add_case_to_suite(suite.id, bad_case.id)
    snapshot = await dataset_svc.create_snapshot(suite.id)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
        )
    )

    runner = ExecutionRunnerService(session=db_session)
    completed_run = await runner.execute_run(run.id)

    assert completed_run.status == "COMPLETED_WITH_FAILURES"
    case_results = await exec_svc.list_case_results(run.id)
    assert len(case_results) == 2

    # Case 0 rendered and succeeded
    assert case_results[0].status == "SUCCESS"

    # Case 1 failed rendering cleanly
    assert case_results[1].status == "FAILED"
    assert case_results[1].failure_code == "RENDER_ERROR"
    assert "type" in (case_results[1].failure_summary or "").lower()


@pytest.mark.anyio
async def test_runner_provider_non_retryable_error(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify non-retryable provider error (HTTP 401 Auth) aborts case without retries."""
    published, snapshot = setup_prompt_and_suite
    exec_svc = ExecutionService(db_session)

    # Injected 401 error
    mock_adapter = MockProviderAdapter(default_rule=MockRule(inject_error="AUTH", fail_attempts=0))
    custom_factory = ProviderAdapterFactory()
    custom_factory.register("mock", lambda cfg: mock_adapter)

    runner = ExecutionRunnerService(
        session=db_session,
        provider_factory=custom_factory,
    )

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
            execution_config={"max_retries": 3},
        )
    )

    completed_run = await runner.execute_run(run.id)

    assert completed_run.status == "COMPLETED_WITH_FAILURES"
    case_results = await exec_svc.list_case_results(run.id)
    assert len(case_results) == 3

    for cr in case_results:
        assert cr.status == "FAILED"
        assert cr.failure_code == "AUTHENTICATION_ERROR"

        # Only 1 attempt made per case because 401 is not retryable
        attempts = await exec_svc.list_provider_attempts(cr.id)
        assert len(attempts) == 1
        assert attempts[0].status == "FAILED"
        assert attempts[0].error_category == "AUTHENTICATION_ERROR"


@pytest.mark.anyio
async def test_runner_provider_transient_retry_and_recovery(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify provider transient failure (503) recovers on retry and records all attempt traces."""
    published, snapshot = setup_prompt_and_suite
    exec_svc = ExecutionService(db_session)

    # Fails 2 times with 503, then succeeds on attempt 3
    mock_adapter = MockProviderAdapter(
        default_rule=MockRule(
            inject_error="SERVER_ERROR",
            fail_attempts=2,
            response_text="Recovered translation pomme banane chat.",
        )
    )
    custom_factory = ProviderAdapterFactory()
    custom_factory.register("mock", lambda cfg: mock_adapter)

    runner = ExecutionRunnerService(
        session=db_session,
        provider_factory=custom_factory,
    )

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
            execution_config={
                "max_retries": 3,
                "retry_base_delay_seconds": 0.001,  # fast test execution
            },
        )
    )

    completed_run = await runner.execute_run(run.id)

    assert completed_run.status == "COMPLETED"

    case_results = await exec_svc.list_case_results(run.id)
    for cr in case_results:
        assert cr.status == "SUCCESS"
        attempts = await exec_svc.list_provider_attempts(cr.id)
        # 3 attempts made: attempt 1 (failed), attempt 2 (failed), attempt 3 (success)
        assert len(attempts) == 3
        assert attempts[0].attempt_number == 1
        assert attempts[0].status == "FAILED"
        assert attempts[0].error_category == "PROVIDER_UNAVAILABLE"

        assert attempts[1].attempt_number == 2
        assert attempts[1].status == "FAILED"

        assert attempts[2].attempt_number == 3
        assert attempts[2].status == "SUCCESS"


@pytest.mark.anyio
async def test_runner_budget_cap_enforcement(db_session: AsyncSession, setup_prompt_and_suite):
    """Verify execution halts and marks remaining cases CANCELLED when budget cap is exceeded."""
    published, snapshot = setup_prompt_and_suite
    exec_svc = ExecutionService(db_session)

    # Provider reports high token counts
    mock_adapter = MockProviderAdapter(
        default_rule=MockRule(
            response_text="pomme banane chat",
            input_tokens=1000000,
            output_tokens=1000000,  # on gpt-4o-mini this is ~0.75 USD
        )
    )
    custom_factory = ProviderAdapterFactory()
    custom_factory.register("mock", lambda cfg: mock_adapter)

    runner = ExecutionRunnerService(
        session=db_session,
        provider_factory=custom_factory,
    )

    # Set tiny budget cap of 0.000001 USD
    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
            execution_config={
                "max_concurrency": 1
            },  # sequential so budget cap triggers after case 0
            max_budget_usd=Decimal("0.000001"),
        )
    )

    # Manually adjust pricing so mock incurs cost in this test
    from unittest.mock import patch

    with patch(
        "app.services.execution_runner_service.calculate_cost_usd",
        return_value=Decimal("0.050000"),
    ):
        completed_run = await runner.execute_run(run.id)

    assert completed_run.status == "COMPLETED_WITH_FAILURES"
    assert completed_run.failure_code == "BUDGET_EXCEEDED"
    assert "budget cap exceeded" in (completed_run.failure_summary or "").lower()

    case_results = await exec_svc.list_case_results(run.id)
    assert len(case_results) == 3

    # Case 0 executed
    assert case_results[0].status == "SUCCESS"

    # Cases 1 and 2 cancelled due to budget breach
    assert case_results[1].status == "CANCELLED"
    assert case_results[1].failure_code == "BUDGET_EXCEEDED"
    assert case_results[2].status == "CANCELLED"
    assert case_results[2].failure_code == "BUDGET_EXCEEDED"


@pytest.mark.anyio
async def test_runner_cooperative_cancellation_pre_dispatch(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify run cancelled before dispatch immediately transitions to CANCELLED."""
    published, snapshot = setup_prompt_and_suite
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
        )
    )

    cancel_token = asyncio.Event()
    cancel_token.set()  # Pre-cancelled

    runner = ExecutionRunnerService(session=db_session)
    cancelled_run = await runner.execute_run(run.id, cancellation_token=cancel_token)

    assert cancelled_run.status == "CANCELLED"
    assert cancelled_run.failure_code == "USER_CANCELLED"

    cases = await exec_svc.list_case_results(run.id)
    assert len(cases) == 0


@pytest.mark.anyio
async def test_runner_preflight_rejection_draft_prompt(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify attempting to run against a DRAFT prompt version is rejected."""
    _, snapshot = setup_prompt_and_suite
    prompt_svc = PromptService(db_session)

    fam = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="Draft Fam", slug="draft-fam")
    )
    draft_ver = await prompt_svc.create_prompt_version(
        fam.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="Hello")],
        ),
    )

    run = ExecutionRun(
        prompt_family_id=fam.id,
        prompt_version_id=draft_ver.id,
        prompt_fingerprint=draft_ver.prompt_fingerprint,
        suite_id=snapshot.suite_id,
        snapshot_id=snapshot.id,
        dataset_fingerprint=snapshot.snapshot_fingerprint,
        execution_fingerprint="EXEC_V1:dummy",
        provider="mock",
        model="mock-model",
        status="QUEUED",
    )
    db_session.add(run)
    await db_session.commit()
    await db_session.refresh(run)

    runner = ExecutionRunnerService(session=db_session)
    with pytest.raises(PromptNotExecutableError):
        await runner.execute_run(run.id)


@pytest.mark.anyio
async def test_runner_preflight_tampered_fingerprint_rejection(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify runner detects prompt fingerprint tampering during preflight."""
    published, snapshot = setup_prompt_and_suite
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
        )
    )

    # Tamper the run's prompt fingerprint
    run.prompt_fingerprint = (
        "PROMPT_V2:corrupted00000000000000000000000000000000000000000000000000000000"
    )
    await db_session.commit()

    runner = ExecutionRunnerService(session=db_session)

    with pytest.raises(ExecutionVerificationError):
        await runner.execute_run(run.id)

    # Verify run was marked FAILED
    reloaded = await exec_svc.get_execution_run(run.id)
    assert reloaded.status == "FAILED"
    assert reloaded.failure_code == "VERIFICATION_FAILED"


@pytest.mark.anyio
async def test_runner_execution_on_terminal_run_rejected(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify attempting to execute a run that is already in terminal state raises ImmutabilityViolation."""
    published, snapshot = setup_prompt_and_suite
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
        )
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="COMPLETED")
    )

    runner = ExecutionRunnerService(session=db_session)
    with pytest.raises(ExecutionImmutabilityViolationError):
        await runner.execute_run(run.id)


@pytest.mark.anyio
async def test_runner_bounded_concurrency_respected(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify that in-process concurrency limiter bounds simultaneous provider calls to max_concurrency."""
    published, _ = setup_prompt_and_suite
    dataset_svc = DatasetService(db_session)
    exec_svc = ExecutionService(db_session)

    # Create suite with 6 cases
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Concurrency Test Suite"))
    for i in range(6):
        tc = await dataset_svc.create_test_case(
            TestCaseCreate(name=f"Case {i}", input_variables={"word": f"word_{i}"})
        )
        await dataset_svc.add_case_to_suite(suite.id, tc.id)
    snapshot = await dataset_svc.create_snapshot(suite.id)

    # Concurrency tracking adapter
    active_calls = 0
    max_observed_active = 0

    class ConcurrencyTrackingAdapter(MockProviderAdapter):
        async def generate(self, request):
            nonlocal active_calls, max_observed_active
            active_calls += 1
            if active_calls > max_observed_active:
                max_observed_active = active_calls
            await asyncio.sleep(0.02)  # small delay to force concurrent in-flight overlap
            active_calls -= 1
            return await super().generate(request)

    custom_factory = ProviderAdapterFactory()
    custom_factory.register("mock", lambda cfg: ConcurrencyTrackingAdapter())

    runner = ExecutionRunnerService(
        session=db_session,
        provider_factory=custom_factory,
    )

    # Bound concurrency to exactly 2
    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
            execution_config={"max_concurrency": 2},
        )
    )

    completed_run = await runner.execute_run(run.id)

    assert completed_run.status == "COMPLETED"
    assert max_observed_active <= 2
    assert max_observed_active >= 1


@pytest.mark.anyio
async def test_runner_mid_flight_cancellation_preserves_completed_cases(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify cancelling during execution preserves completed cases and marks remaining CANCELLED."""
    published, _ = setup_prompt_and_suite
    dataset_svc = DatasetService(db_session)
    exec_svc = ExecutionService(db_session)

    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Mid Cancel Suite"))
    for i in range(4):
        tc = await dataset_svc.create_test_case(
            TestCaseCreate(name=f"Cancel Case {i}", input_variables={"word": f"w_{i}"})
        )
        await dataset_svc.add_case_to_suite(suite.id, tc.id)
    snapshot = await dataset_svc.create_snapshot(suite.id)

    cancel_token = asyncio.Event()

    class MidCancelAdapter(MockProviderAdapter):
        async def generate(self, request):
            # When case 0 completes, trigger cancellation for subsequent cases
            cancel_token.set()
            return await super().generate(request)

    custom_factory = ProviderAdapterFactory()
    custom_factory.register("mock", lambda cfg: MidCancelAdapter())

    runner = ExecutionRunnerService(
        session=db_session,
        provider_factory=custom_factory,
    )

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
            execution_config={"max_concurrency": 1},  # sequential
        )
    )

    cancelled_run = await runner.execute_run(run.id, cancellation_token=cancel_token)

    assert cancelled_run.status == "CANCELLED"
    assert cancelled_run.failure_code == "USER_CANCELLED"

    case_results = await exec_svc.list_case_results(run.id)
    assert len(case_results) == 4

    # First case completed successfully
    assert case_results[0].status == "SUCCESS"

    # Subsequent cases cancelled
    for cr in case_results[1:]:
        assert cr.status == "CANCELLED"
        assert cr.failure_code == "CANCELLED"


@pytest.mark.anyio
async def test_runner_preflight_tampered_snapshot_fingerprint_rejection(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify runner preflight detects tampered suite snapshot fingerprint."""
    published, snapshot = setup_prompt_and_suite
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
        )
    )

    # Tamper the run's dataset fingerprint
    run.dataset_fingerprint = (
        "DATASET_V2:corrupted00000000000000000000000000000000000000000000000000000000"
    )
    await db_session.commit()

    runner = ExecutionRunnerService(session=db_session)

    with pytest.raises(ExecutionVerificationError):
        await runner.execute_run(run.id)

    reloaded = await exec_svc.get_execution_run(run.id)
    assert reloaded.status == "FAILED"
    assert reloaded.failure_code == "VERIFICATION_FAILED"


@pytest.mark.anyio
async def test_runner_default_assertions_and_case_overrides(
    db_session: AsyncSession, setup_prompt_and_suite
):
    """Verify suite default_assertions and case_overrides in assertion_config are evaluated."""
    published, snapshot = setup_prompt_and_suite
    exec_svc = ExecutionService(db_session)

    cases = snapshot.snapshot_content["cases"]
    case_0_id = cases[0]["case_id"]

    # Configure default assertion for valid json, and case override for case 0
    assertion_config = {
        "default_assertions": [{"evaluator_type": "json_validity", "name": "suite_json_check"}],
        "case_overrides": {
            case_0_id: [
                {
                    "evaluator_type": "exact_match",
                    "name": "case_0_exact",
                    "config": {
                        "expected": '{"status": "ok", "result": "pomme"}',
                        "case_sensitive": True,
                    },
                }
            ]
        },
    }

    # Mock provider returning valid JSON containing the expected translation words
    rules = [
        MockRule(match_text="apple", response_text='{"status": "ok", "result": "pomme"}'),
        MockRule(match_text="banana", response_text='{"status": "ok", "result": "banane"}'),
        MockRule(match_text="cat", response_text='{"status": "ok", "result": "chat"}'),
    ]
    custom_factory = ProviderAdapterFactory()
    custom_factory.register("mock", lambda cfg: MockProviderAdapter(rules=rules))

    runner = ExecutionRunnerService(
        session=db_session,
        provider_factory=custom_factory,
    )

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
            assertion_config=assertion_config,
        )
    )

    completed_run = await runner.execute_run(run.id)

    assert completed_run.status == "COMPLETED"

    # Case 0 should have evaluated both default_assertions and case_overrides
    case_results = await exec_svc.list_case_results(run.id)
    cr_0_assts = await exec_svc.list_assertion_results(case_results[0].id)
    asst_types_0 = [a.assertion_type for a in cr_0_assts]
    assert "json_validity" in asst_types_0
    assert "exact_match" in asst_types_0
