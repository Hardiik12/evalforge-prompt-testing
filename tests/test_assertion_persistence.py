"""Integration tests for AssertionService database persistence, immutability, and duplicate protection."""

from decimal import Decimal

import pytest

from app.core.assertion.exceptions import DuplicateAssertionError
from app.core.exceptions import ExecutionImmutabilityViolationError
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.execution import (
    ExecutionCaseResultCreate,
    ExecutionCaseResultUpdate,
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
from app.services.assertion_service import AssertionService
from app.services.dataset_service import DatasetService
from app.services.execution_service import ExecutionService
from app.services.prompt_service import PromptService


@pytest.fixture
async def setup_case_for_assertions(db_session):
    prompt_svc = PromptService(db_session)
    dataset_svc = DatasetService(db_session)
    exec_svc = ExecutionService(db_session)

    # 1. Prompt
    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="Assert Prompt", slug="assert-prompt")
    )
    v1 = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="Calculate {{val}}")],
            variable_definitions=[
                VariableDefinition(name="val", type=VariableType.STRING, required=True)
            ],
        ),
    )
    published = await prompt_svc.publish_prompt_version(family.id, v1.version_number)

    # 2. Dataset
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Assert Suite"))
    case = await dataset_svc.create_test_case(
        TestCaseCreate(name="Assert Case", input_variables={"val": "10+5"})
    )
    await dataset_svc.add_case_to_suite(suite.id, case.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    # 3. Execution Run
    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
            concurrency_limit=1,
            max_budget_usd=Decimal("5.000000"),
        )
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )

    # 4. Case Result
    case_source_id = snapshot.snapshot_content["cases"][0]["case_id"]
    cr = await exec_svc.create_case_result(
        run.id,
        ExecutionCaseResultCreate(
            test_case_source_id=case_source_id,
            case_order=0,
            rendered_prompt=[{"role": "user", "content": "Calculate 10+5"}],
            status="RUNNING",
        ),
    )
    cr = await exec_svc.update_case_result(
        cr.id,
        ExecutionCaseResultUpdate(
            status="SUCCESS",
            response_content='{"result": 15, "api_key": "sk-ant-api03-abcdef1234567890abcdef"}',
        ),
    )

    return run, cr


@pytest.mark.anyio
async def test_evaluate_and_persist_case_assertions_success(db_session, setup_case_for_assertions):
    run, cr = setup_case_for_assertions
    assertion_svc = AssertionService(db_session)

    specs = [
        {"name": "check_json", "assertion_type": "json_validity"},
        {
            "name": "check_keys",
            "assertion_type": "required_keys",
            "keys": ["result"],
            "depends_on": "check_json",
        },
        {
            "name": "check_math",
            "assertion_type": "numeric_tolerance",
            "expected": 15.0,
            "tolerance": 0.0,
            "json_path": "result",
        },
    ]

    persisted = await assertion_svc.evaluate_and_persist_case_assertions(cr.id, specs)

    assert len(persisted) == 3
    assert persisted[0].assertion_type == "json_validity"
    assert persisted[0].status == "PASSED"
    assert persisted[1].assertion_type == "required_keys"
    assert persisted[1].status == "PASSED"
    assert persisted[2].assertion_type == "numeric_tolerance"
    assert persisted[2].status == "PASSED"
    assert persisted[2].actual_value == 15.0

    # Verify query
    all_assertions = await assertion_svc.list_case_assertions(cr.id)
    assert len(all_assertions) == 3
    assert [a.assertion_type for a in all_assertions] == [
        "json_validity",
        "required_keys",
        "numeric_tolerance",
    ]


@pytest.mark.anyio
async def test_assertion_persistence_secret_redaction(db_session, setup_case_for_assertions):
    run, cr = setup_case_for_assertions
    assertion_svc = AssertionService(db_session)

    # Check not_contains looking for a secret, and exact match that fails with secret in actual_value
    specs = [
        {"assertion_type": "exact_match", "expected": "Clean math output"},
    ]

    persisted = await assertion_svc.evaluate_and_persist_case_assertions(cr.id, specs)
    assert len(persisted) == 1
    asr = persisted[0]
    assert asr.status == "FAILED"

    # Verify that secret in cr.response_content is redacted in the actual_value stored in the DB
    assert "sk-ant-api03" not in (asr.actual_value or "")
    assert "[REDACTED_ANTHROPIC_API_KEY]" in (asr.actual_value or "")


@pytest.mark.anyio
async def test_assertion_duplicate_prevention(db_session, setup_case_for_assertions):
    run, cr = setup_case_for_assertions
    assertion_svc = AssertionService(db_session)

    specs = [{"assertion_type": "json_validity"}]
    await assertion_svc.evaluate_and_persist_case_assertions(cr.id, specs)

    # Calling a second time without allow_overwrite should raise DuplicateAssertionError
    with pytest.raises(DuplicateAssertionError) as exc_info:
        await assertion_svc.evaluate_and_persist_case_assertions(cr.id, specs)
    assert "already exist" in str(exc_info.value)


@pytest.mark.anyio
async def test_assertion_terminal_immutability_enforced(db_session, setup_case_for_assertions):
    run, cr = setup_case_for_assertions
    exec_svc = ExecutionService(db_session)
    assertion_svc = AssertionService(db_session)

    # Transition run to COMPLETED (terminal)
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="COMPLETED")
    )

    specs = [{"assertion_type": "json_validity"}]
    with pytest.raises(ExecutionImmutabilityViolationError) as exc_info:
        await assertion_svc.evaluate_and_persist_case_assertions(cr.id, specs)
    assert "terminal state" in str(exc_info.value)
