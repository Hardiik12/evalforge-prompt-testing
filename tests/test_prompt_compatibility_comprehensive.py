"""Comprehensive test suite for Prompt Compatibility Policy: Hard Errors vs Warnings."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.prompt import PromptFamilyCreate, PromptVersionCreate
from app.services.dataset_service import DatasetService
from app.services.prompt_service import PromptService


@pytest.fixture
async def prompt_with_complex_contract(db_session: AsyncSession) -> tuple[str, str]:
    """Create a prompt family and published version with diverse variable requirements."""
    p_service = PromptService(db_session)
    family = await p_service.create_prompt_family(
        PromptFamilyCreate(name="Contract Family", slug="contract-family")
    )
    version = await p_service.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[
                {
                    "role": "user",
                    "template": "Req: {{ req_var }}. Def: {{ def_var }}. Opt: {{ opt_var }}. Num: {{ num_var }}",
                }
            ],
            variable_definitions=[
                {
                    "name": "req_var",
                    "type": "string",
                    "is_required": True,
                    "description": "Required no default",
                },
                {
                    "name": "def_var",
                    "type": "string",
                    "is_required": True,
                    "default": "standard_default",
                },
                {
                    "name": "opt_var",
                    "type": "string",
                    "is_required": False,
                    "description": "Optional without default",
                },
                {
                    "name": "num_var",
                    "type": "number",
                    "is_required": True,
                    "description": "Strict number",
                },
            ],
        ),
    )
    await p_service.publish_prompt_version(family.id, version.id)
    return family.id, version.id


@pytest.mark.anyio
async def test_prompt_compat_missing_required_without_default_fails(
    db_session: AsyncSession,
    prompt_with_complex_contract: tuple[str, str],
):
    """Verify missing a required variable without default produces a hard validation failure."""
    _, version_id = prompt_with_complex_contract
    service = DatasetService(db_session)

    suite = await service.create_test_suite(
        TestSuiteCreate(name="Missing Req Suite", prompt_version_id=version_id)
    )
    # req_var is missing!
    tc = await service.create_test_case(
        TestCaseCreate(
            name="Missing Req Case",
            input_variables={"num_var": 42},
            expected_outcomes={"result": "valid"},
        )
    )
    await service.add_case_to_suite(suite.id, tc.id)

    res = await service.validate_suite(suite.id)
    assert res.is_valid is False
    assert len(res.errors) >= 1
    assert any(err.get("type") == "PROMPT_CONTRACT_MISMATCH" for err in res.errors)
    assert "Missing required prompt variable: 'req_var'" in str(res.errors)


@pytest.mark.anyio
async def test_prompt_compat_missing_required_with_default_passes(
    db_session: AsyncSession,
    prompt_with_complex_contract: tuple[str, str],
):
    """Verify missing a required variable that has a default passes validation."""
    _, version_id = prompt_with_complex_contract
    service = DatasetService(db_session)

    suite = await service.create_test_suite(
        TestSuiteCreate(name="Default Var Suite", prompt_version_id=version_id)
    )
    # def_var is omitted, but has default "standard_default"
    tc = await service.create_test_case(
        TestCaseCreate(
            name="Default Var Case",
            input_variables={"req_var": "supplied", "num_var": 100},
            expected_outcomes={"ok": True},
        )
    )
    await service.add_case_to_suite(suite.id, tc.id)

    res = await service.validate_suite(suite.id)
    assert res.is_valid is True
    assert len(res.errors) == 0


@pytest.mark.anyio
async def test_prompt_compat_missing_optional_passes(
    db_session: AsyncSession,
    prompt_with_complex_contract: tuple[str, str],
):
    """Verify missing an optional variable without default passes validation."""
    _, version_id = prompt_with_complex_contract
    service = DatasetService(db_session)

    suite = await service.create_test_suite(
        TestSuiteCreate(name="Opt Var Suite", prompt_version_id=version_id)
    )
    # opt_var is omitted
    tc = await service.create_test_case(
        TestCaseCreate(
            name="Opt Var Case",
            input_variables={"req_var": "val", "num_var": 5},
            expected_outcomes={"ok": True},
        )
    )
    await service.add_case_to_suite(suite.id, tc.id)

    res = await service.validate_suite(suite.id)
    assert res.is_valid is True


@pytest.mark.anyio
async def test_prompt_compat_explicit_null_behavior(
    db_session: AsyncSession,
    prompt_with_complex_contract: tuple[str, str],
):
    """Verify explicit null for required variable fails, but passes for optional variable."""
    _, version_id = prompt_with_complex_contract
    service = DatasetService(db_session)

    # 1. Null for required -> fails
    suite1 = await service.create_test_suite(
        TestSuiteCreate(name="Null Req Suite", prompt_version_id=version_id)
    )
    tc1 = await service.create_test_case(
        TestCaseCreate(
            name="Null Req Case",
            input_variables={"req_var": None, "num_var": 5},
            expected_outcomes={"ok": True},
        )
    )
    await service.add_case_to_suite(suite1.id, tc1.id)
    res1 = await service.validate_suite(suite1.id)
    assert res1.is_valid is False

    # 2. Null for optional -> passes
    suite2 = await service.create_test_suite(
        TestSuiteCreate(name="Null Opt Suite", prompt_version_id=version_id)
    )
    tc2 = await service.create_test_case(
        TestCaseCreate(
            name="Null Opt Case",
            input_variables={"req_var": "valid", "opt_var": None, "num_var": 5},
            expected_outcomes={"ok": True},
        )
    )
    await service.add_case_to_suite(suite2.id, tc2.id)
    res2 = await service.validate_suite(suite2.id)
    assert res2.is_valid is True


@pytest.mark.anyio
async def test_prompt_compat_empty_string_for_required_string_passes(
    db_session: AsyncSession,
    prompt_with_complex_contract: tuple[str, str],
):
    """Verify empty string for a required string variable passes validation."""
    _, version_id = prompt_with_complex_contract
    service = DatasetService(db_session)

    suite = await service.create_test_suite(
        TestSuiteCreate(name="Empty Str Suite", prompt_version_id=version_id)
    )
    tc = await service.create_test_case(
        TestCaseCreate(
            name="Empty Str Case",
            input_variables={"req_var": "", "num_var": 99},
            expected_outcomes={"ok": True},
        )
    )
    await service.add_case_to_suite(suite.id, tc.id)

    res = await service.validate_suite(suite.id)
    assert res.is_valid is True


@pytest.mark.anyio
async def test_prompt_compat_type_mismatch_fails(
    db_session: AsyncSession,
    prompt_with_complex_contract: tuple[str, str],
):
    """Verify supplying string for number variable fails validation."""
    _, version_id = prompt_with_complex_contract
    service = DatasetService(db_session)

    suite = await service.create_test_suite(
        TestSuiteCreate(name="Type Mismatch Suite", prompt_version_id=version_id)
    )
    # num_var supplied as string "not_a_number"
    tc = await service.create_test_case(
        TestCaseCreate(
            name="Mismatch Case",
            input_variables={"req_var": "ok", "num_var": "not_a_number"},
            expected_outcomes={"ok": True},
        )
    )
    await service.add_case_to_suite(suite.id, tc.id)

    res = await service.validate_suite(suite.id)
    assert res.is_valid is False
    assert any(err.get("type") == "PROMPT_CONTRACT_MISMATCH" for err in res.errors)


@pytest.mark.anyio
async def test_prompt_compat_undeclared_variables_produce_warning_not_failure(
    db_session: AsyncSession,
    prompt_with_complex_contract: tuple[str, str],
):
    """Verify supplying extra undeclared variables yields warning without failing is_valid."""
    _, version_id = prompt_with_complex_contract
    service = DatasetService(db_session)

    suite = await service.create_test_suite(
        TestSuiteCreate(name="Extra Vars Suite", prompt_version_id=version_id)
    )
    # extra_foo and extra_bar are not declared in template
    tc = await service.create_test_case(
        TestCaseCreate(
            name="Extra Vars Case",
            input_variables={
                "req_var": "hello",
                "num_var": 12,
                "extra_foo": "ignored_value",
                "extra_bar": 999,
            },
            expected_outcomes={"out": "val"},
        )
    )
    await service.add_case_to_suite(suite.id, tc.id)

    res = await service.validate_suite(suite.id)
    assert res.is_valid is True, "Undeclared variables should NOT invalidate the suite"
    assert len(res.errors) == 0
    assert any(w.get("type") == "UNDECLARED_INPUT_VARIABLES" for w in res.warnings)
    w = next(w for w in res.warnings if w.get("type") == "UNDECLARED_INPUT_VARIABLES")
    assert "extra_bar" in w["variables"]
    assert "extra_foo" in w["variables"]


@pytest.mark.anyio
async def test_prompt_compat_empty_expected_outcomes_produces_warning(
    db_session: AsyncSession,
    prompt_with_complex_contract: tuple[str, str],
):
    """Verify empty expected outcomes generates warning without failing validation."""
    _, version_id = prompt_with_complex_contract
    service = DatasetService(db_session)

    suite = await service.create_test_suite(
        TestSuiteCreate(name="Empty Outcomes Suite", prompt_version_id=version_id)
    )
    tc = await service.create_test_case(
        TestCaseCreate(
            name="No Outcomes Case",
            input_variables={"req_var": "ok", "num_var": 1},
            expected_outcomes={},  # Empty!
        )
    )
    await service.add_case_to_suite(suite.id, tc.id)

    res = await service.validate_suite(suite.id)
    assert res.is_valid is True
    assert any(w.get("type") == "EMPTY_EXPECTED_OUTCOMES" for w in res.warnings)
