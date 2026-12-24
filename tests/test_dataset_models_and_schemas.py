"""Unit tests for TestCase and TestSuite models, schemas, and secret detection."""

import pytest
from pydantic import ValidationError

from app.core.exceptions import SecretDetectedError
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.services.dataset_service import detect_secrets_in_structure, validate_test_case_secrets


def test_test_case_create_valid_schema():
    """Verify standard valid test case schema creation."""
    payload = TestCaseCreate(
        name="Basic Arithmetic Test",
        description="Verify prompt handles math addition",
        input_variables={"a": 5, "b": 10, "nested": {"currency": "USD"}},
        expected_outcomes={"exact_answer": "15", "contains": ["15"]},
        tags=["math", "arithmetic"],
        category="reasoning",
        metadata={"priority": "high"},
    )
    assert payload.name == "Basic Arithmetic Test"
    assert payload.input_variables["a"] == 5
    assert payload.expected_outcomes["exact_answer"] == "15"


def test_test_case_create_empty_name_fails():
    """Verify empty or missing test case name fails validation."""
    with pytest.raises(ValidationError):
        TestCaseCreate(name="")


def test_secret_detection_openai_api_key():
    """Verify OpenAI-style API keys in test input variables are detected and rejected."""
    inputs = {"prompt_context": "Here is the key: sk-abcdef1234567890abcdef1234567890"}
    violations = detect_secrets_in_structure(inputs)
    assert len(violations) > 0
    assert "OpenAI API key" in violations[0]

    with pytest.raises(SecretDetectedError):
        validate_test_case_secrets(inputs)


def test_secret_detection_bearer_token():
    """Verify Bearer authentication tokens are detected and rejected."""
    inputs = {"auth_header": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.t-ID"}
    violations = detect_secrets_in_structure(inputs)
    assert len(violations) > 0

    with pytest.raises(SecretDetectedError):
        validate_test_case_secrets(inputs)


def test_secret_detection_private_key():
    """Verify RSA / EC private key headers are detected and rejected."""
    inputs = {"key_data": "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA..."}
    violations = detect_secrets_in_structure(inputs)
    assert len(violations) > 0
    assert "Private Key" in violations[0]


def test_secret_detection_safe_placeholder_allowed():
    """Verify dummy test placeholders like 'dummy', 'test', 'example' do not trigger false positives."""
    inputs = {
        "password": "test_placeholder",
        "api_key": "dummy_key",
        "secret": "sample_secret",
    }
    violations = detect_secrets_in_structure(inputs)
    assert len(violations) == 0


def test_test_suite_create_valid_schema():
    """Verify valid test suite schema instantiation."""
    suite = TestSuiteCreate(
        name="Reasoning Regression Suite",
        description="Covers logic and chain-of-thought tests",
        tags=["regression", "reasoning"],
        prompt_family_id="pmt_123456",
        prompt_version_id="ver_987654",
    )
    assert suite.name == "Reasoning Regression Suite"
    assert suite.prompt_family_id == "pmt_123456"
