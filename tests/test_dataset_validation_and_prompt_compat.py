"""Integration tests for Test Suite validation and Prompt Version contract compatibility."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.prompt import (
    MessageRole,
    MessageTemplate,
    PromptFamilyCreate,
    PromptVersionCreate,
    VariableDefinition,
    VariableType,
)
from app.services.dataset_service import DatasetService
from app.services.prompt_service import PromptService


@pytest.mark.anyio
async def test_validate_empty_suite_reports_error(db_session: AsyncSession):
    """Verify validating an empty test suite flags an error."""
    service = DatasetService(db_session)
    suite = await service.create_test_suite(TestSuiteCreate(name="Empty Suite"))

    result = await service.validate_suite(suite.id)
    assert not result.is_valid
    assert result.case_count == 0
    assert any(e["type"] == "EMPTY_SUITE" for e in result.errors)


@pytest.mark.anyio
async def test_validate_suite_with_valid_cases(db_session: AsyncSession):
    """Verify validating a populated suite with expected outcomes passes cleanly."""
    service = DatasetService(db_session)
    suite = await service.create_test_suite(TestSuiteCreate(name="Valid Suite"))
    tc = await service.create_test_case(
        TestCaseCreate(
            name="Valid Case",
            input_variables={"query": "test"},
            expected_outcomes={"expected_status": 200},
        )
    )
    await service.add_case_to_suite(suite.id, tc.id)

    result = await service.validate_suite(suite.id)
    assert result.is_valid
    assert result.case_count == 1
    assert len(result.errors) == 0


@pytest.mark.anyio
async def test_validate_suite_flags_empty_expected_outcomes_warning(db_session: AsyncSession):
    """Verify empty expected outcomes trigger a validation warning rather than fatal error."""
    service = DatasetService(db_session)
    suite = await service.create_test_suite(TestSuiteCreate(name="Warning Suite"))
    tc = await service.create_test_case(
        TestCaseCreate(
            name="No Outcomes Case",
            input_variables={"query": "test"},
            expected_outcomes={},
        )
    )
    await service.add_case_to_suite(suite.id, tc.id)

    result = await service.validate_suite(suite.id)
    assert result.is_valid  # Still valid, warning only
    assert len(result.warnings) > 0
    assert any(w["type"] == "EMPTY_EXPECTED_OUTCOMES" for w in result.warnings)


@pytest.mark.anyio
async def test_prompt_version_compatibility_validation(db_session: AsyncSession):
    """Verify test cases are validated against the associated prompt version's variable contract."""
    prompt_service = PromptService(db_session)
    dataset_service = DatasetService(db_session)

    # 1. Create Prompt Family and Published Version
    fam = await prompt_service.create_prompt_family(
        PromptFamilyCreate(name="QA Family", slug="qa-family")
    )
    ver = await prompt_service.create_prompt_version(
        fam.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[
                MessageTemplate(
                    role=MessageRole.USER,
                    template="Query: {{ user_query }}, Limit: {{ max_results }}",
                )
            ],
            variable_definitions=[
                VariableDefinition(name="user_query", type=VariableType.STRING, is_required=True),
                VariableDefinition(name="max_results", type=VariableType.NUMBER, is_required=True),
            ],
        ),
    )
    await prompt_service.publish_prompt_version(fam.id, "1.0.0")

    # 2. Create Suite linked to this prompt version
    suite = await dataset_service.create_test_suite(
        TestSuiteCreate(
            name="QA Test Suite",
            prompt_family_id=fam.id,
            prompt_version_id=ver.id,
        )
    )

    # 3. Add case with MISSING required variable 'max_results'
    tc_bad = await dataset_service.create_test_case(
        TestCaseCreate(
            name="Incomplete Case",
            input_variables={"user_query": "search term"},  # missing max_results
            expected_outcomes={"results_count": 5},
        )
    )
    await dataset_service.add_case_to_suite(suite.id, tc_bad.id)

    res_bad = await dataset_service.validate_suite(suite.id)
    assert not res_bad.is_valid
    assert any(e["type"] == "PROMPT_CONTRACT_MISMATCH" for e in res_bad.errors)

    # 4. Remove bad case and add case with TYPE MISMATCH ('max_results' as string instead of number)
    await dataset_service.remove_case_from_suite(suite.id, tc_bad.id)

    tc_type_err = await dataset_service.create_test_case(
        TestCaseCreate(
            name="Type Error Case",
            input_variables={"user_query": "search term", "max_results": "NOT_A_NUMBER"},
            expected_outcomes={"results_count": 5},
        )
    )
    await dataset_service.add_case_to_suite(suite.id, tc_type_err.id)

    res_type = await dataset_service.validate_suite(suite.id)
    assert not res_type.is_valid

    # 5. Remove and add fully compliant case
    await dataset_service.remove_case_from_suite(suite.id, tc_type_err.id)

    tc_good = await dataset_service.create_test_case(
        TestCaseCreate(
            name="Compliant Case",
            input_variables={"user_query": "search term", "max_results": 10},
            expected_outcomes={"results_count": 10},
        )
    )
    await dataset_service.add_case_to_suite(suite.id, tc_good.id)

    res_good = await dataset_service.validate_suite(suite.id)
    assert res_good.is_valid
    assert res_good.prompt_compatibility is not None
    assert res_good.prompt_compatibility["is_compatible"]
