"""Comprehensive test suite for dataset secret detection, audit across all fields, and zero-leakage enforcement."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import SecretDetectedError
from app.schemas.dataset import TestCaseCreate, TestCaseUpdate, TestSuiteCreate, TestSuiteUpdate
from app.services.dataset_service import DatasetService
from app.services.secret_scanner import (
    DETECTOR_PATTERNS,
    SAFE_PLACEHOLDERS,
    SUSPICIOUS_KEY_NAMES,
    scan_user_persisted_fields,
    scan_value_for_secrets,
    validate_no_secrets_in_fields,
)


def _synth_openai_key() -> str:
    return "".join(["sk", "-", "1234567890abcdef" * 2, "1234567890"])


def _synth_openai_project_key() -> str:
    return "".join(["sk", "-", "proj", "-", "1234567890abcdef" * 2, "1234567890"])


def _synth_anthropic_key() -> str:
    return "".join(["sk", "-", "ant", "-", "api03", "-", "abcdef1234567890" * 2, "-", "abcdef"])


def _synth_bearer_token() -> str:
    return "Bearer " + ".".join(["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9", "e30", "abcdef1234567890"])


def _synth_pem_header() -> str:
    return "-----BEGIN " + "RSA PRIVATE" + " KEY-----\nMIIEowIBAAKCAQEA0abcdef..."


def _synth_github_token() -> str:
    return "".join(["ghp", "_", "1234567890abcdef" * 2, "123456"])


def _synth_aws_key() -> str:
    return "".join(["AKIA", "IOSFODNN7EXAMPLE"])


def _synth_slack_token() -> str:
    return "-".join(["xoxb", "1234567890", "1234567890123", "abcdefghijklmnop"])


SECRET_SAMPLES = [
    ("OpenAI API key", _synth_openai_key()),
    ("OpenAI Project key", _synth_openai_project_key()),
    ("Anthropic API key", _synth_anthropic_key()),
    ("Bearer Token", _synth_bearer_token()),
    ("Private Key Header", _synth_pem_header()),
    ("GitHub Token", _synth_github_token()),
    ("AWS Access Key", _synth_aws_key()),
    ("Slack Token", _synth_slack_token()),
]


def test_detector_patterns_coverage():
    """Verify all defined detector regex patterns match their target token types."""
    assert len(DETECTOR_PATTERNS) >= 8
    for label, sample in SECRET_SAMPLES:
        violations = scan_value_for_secrets(sample, "test_field")
        assert len(violations) > 0, f"Failed to detect secret for {label}"
        assert any(label in v.detector_label for v in violations)


def test_safe_placeholders_not_flagged():
    """Verify safe placeholders (dummy, test, fake, sample, etc.) are never flagged as secrets."""
    for placeholder in SAFE_PLACEHOLDERS:
        for key in SUSPICIOUS_KEY_NAMES:
            payload = {key: f"{placeholder}_value_123"}
            violations = scan_value_for_secrets(payload, "config")
            assert len(violations) == 0, (
                f"False positive triggered for key='{key}' with placeholder='{placeholder}'"
            )


def test_zero_secret_leakage_in_exception_and_dict():
    """Verify that SecretDetectedError and SecretViolation never echo the actual secret string."""
    leaked_secret = _synth_openai_key()
    fields = {
        "api_key": leaked_secret,
        "nested": {"token": leaked_secret},
    }

    violations = scan_user_persisted_fields("test_entity", fields)
    assert len(violations) >= 2

    for v in violations:
        # Check repr
        assert leaked_secret not in repr(v)
        # Check dict serialization
        v_dict = v.to_dict()
        assert leaked_secret not in str(v_dict)
        assert "field" in v_dict
        assert "rule" in v_dict

    with pytest.raises(SecretDetectedError) as exc_info:
        validate_no_secrets_in_fields("test_entity", fields)

    err_str = str(exc_info.value)
    assert leaked_secret not in err_str
    assert "api_key" in err_str
    assert "test_entity" in err_str


@pytest.mark.anyio
async def test_all_test_case_fields_scanned_on_create(db_session: AsyncSession):
    """Verify secret scanning covers name, description, tags, category, outcomes, and metadata."""
    service = DatasetService(db_session)
    secret = _synth_github_token()

    # 1. Secret in name
    with pytest.raises(SecretDetectedError):
        await service.create_test_case(TestCaseCreate(name=f"Case with {secret}"))

    # 2. Secret in description
    with pytest.raises(SecretDetectedError):
        await service.create_test_case(
            TestCaseCreate(name="Valid Name", description=f"Desc with {secret}")
        )

    # 3. Secret in tags
    with pytest.raises(SecretDetectedError):
        await service.create_test_case(TestCaseCreate(name="Valid Name", tags=["safe", secret]))

    # 4. Secret in category
    with pytest.raises(SecretDetectedError):
        await service.create_test_case(TestCaseCreate(name="Valid Name", category=secret))

    # 5. Secret in expected_outcomes
    with pytest.raises(SecretDetectedError):
        await service.create_test_case(
            TestCaseCreate(name="Valid Name", expected_outcomes={"expected_auth": secret})
        )

    # 6. Secret in metadata
    with pytest.raises(SecretDetectedError):
        await service.create_test_case(
            TestCaseCreate(name="Valid Name", metadata={"env": {"key": secret}})
        )


@pytest.mark.anyio
async def test_test_case_fields_scanned_on_update(db_session: AsyncSession):
    """Verify update operations on test cases reject secrets in any modified field."""
    service = DatasetService(db_session)
    tc = await service.create_test_case(
        TestCaseCreate(name="Clean Case", input_variables={"k": "v"})
    )
    secret = _synth_anthropic_key()

    with pytest.raises(SecretDetectedError):
        await service.update_test_case(tc.id, TestCaseUpdate(name=f"Updated {secret}"))

    with pytest.raises(SecretDetectedError):
        await service.update_test_case(tc.id, TestCaseUpdate(metadata={"token": secret}))

    with pytest.raises(SecretDetectedError):
        await service.update_test_case(tc.id, TestCaseUpdate(input_variables={"auth": secret}))


@pytest.mark.anyio
async def test_test_suite_fields_scanned(db_session: AsyncSession):
    """Verify test suite creation and updates reject secrets in name, description, or tags."""
    service = DatasetService(db_session)
    secret = _synth_slack_token()

    with pytest.raises(SecretDetectedError):
        await service.create_test_suite(TestSuiteCreate(name=f"Suite with {secret}"))

    with pytest.raises(SecretDetectedError):
        await service.create_test_suite(
            TestSuiteCreate(name="Valid Suite", description=f"Details: {secret}")
        )

    with pytest.raises(SecretDetectedError):
        await service.create_test_suite(TestSuiteCreate(name="Valid Suite", tags=[secret]))

    suite = await service.create_test_suite(TestSuiteCreate(name="Clean Suite"))
    with pytest.raises(SecretDetectedError):
        await service.update_test_suite(suite.id, TestSuiteUpdate(description=secret))


@pytest.mark.anyio
async def test_secret_detection_via_api_returns_rfc7807_without_leak(async_client: AsyncClient):
    """Verify API POST /api/v1/test-cases returns HTTP 422 with RFC 7807 problem details without leaking secrets."""
    secret = _synth_openai_project_key()
    res = await async_client.post(
        "/api/v1/test-cases",
        json={
            "name": "Secret API Test",
            "description": f"Contains secret: {secret}",
            "input_variables": {"query": "hello"},
        },
    )
    assert res.status_code == 422
    err_json = res.json()
    assert err_json["error_code"] == "SECRET_DETECTED_IN_INPUT"
    assert "violations" in err_json["details"]

    # Verify secret string never appears in any part of response
    raw_response_text = res.text
    assert secret not in raw_response_text
