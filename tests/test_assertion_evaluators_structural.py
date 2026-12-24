"""Tests for Structural assertion evaluators: json_validity, json_schema, and required_keys."""

import pytest

from app.core.assertion.evaluators.json_schema import JsonSchemaEvaluator
from app.core.assertion.evaluators.json_validity import JsonValidityEvaluator
from app.core.assertion.evaluators.required_keys import RequiredKeysEvaluator
from app.core.assertion.exceptions import InvalidSpecificationError
from app.core.assertion.types import AssertionContext, AssertionStatus

# -----------------------------------------------------------------------------
# JsonValidityEvaluator Tests
# -----------------------------------------------------------------------------


@pytest.mark.anyio
async def test_json_validity_success():
    evaluator = JsonValidityEvaluator()
    spec = evaluator.validate_specification({})
    res = await evaluator.evaluate('{"name": "Alice", "score": 98.5}', spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED
    assert res.score == 1.0


@pytest.mark.anyio
async def test_json_validity_with_markdown_fences():
    evaluator = JsonValidityEvaluator()
    spec = evaluator.validate_specification({"allow_markdown_fences": True})
    text = '```json\n{\n  "status": "ok"\n}\n```'
    res = await evaluator.evaluate(text, spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED
    assert res.score == 1.0


@pytest.mark.anyio
async def test_json_validity_fences_disallowed():
    evaluator = JsonValidityEvaluator()
    spec = evaluator.validate_specification({"allow_markdown_fences": False})
    text = '```json\n{"status": "ok"}\n```'
    res = await evaluator.evaluate(text, spec, AssertionContext())
    assert res.status == AssertionStatus.FAILED
    assert "Invalid JSON syntax" in (res.failure_message or "")


@pytest.mark.anyio
async def test_json_validity_syntax_error_details():
    evaluator = JsonValidityEvaluator()
    spec = evaluator.validate_specification({})
    invalid_json = '{"name": "Alice", "score": }'
    res = await evaluator.evaluate(invalid_json, spec, AssertionContext())
    assert res.status == AssertionStatus.FAILED
    assert res.score == 0.0
    assert "Invalid JSON syntax at line 1, col" in (res.failure_message or "")


@pytest.mark.anyio
async def test_json_validity_expected_type_object():
    evaluator = JsonValidityEvaluator()
    spec = evaluator.validate_specification({"expected_type": "object"})
    # Array instead of object fails
    res_array = await evaluator.evaluate("[1, 2, 3]", spec, AssertionContext())
    assert res_array.status == AssertionStatus.FAILED
    assert "Expected JSON object at root" in (res_array.failure_message or "")

    # Object succeeds
    res_obj = await evaluator.evaluate('{"key": "value"}', spec, AssertionContext())
    assert res_obj.status == AssertionStatus.PASSED


# -----------------------------------------------------------------------------
# JsonSchemaEvaluator Tests
# -----------------------------------------------------------------------------


@pytest.mark.anyio
async def test_json_schema_draft7_success():
    evaluator = JsonSchemaEvaluator()
    schema = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "age": {"type": "integer", "minimum": 0},
        },
        "required": ["name", "age"],
    }
    spec = evaluator.validate_specification({"schema": schema, "draft": "draft-07"})
    valid_data = '{"name": "Bob", "age": 30}'
    res = await evaluator.evaluate(valid_data, spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED
    assert res.score == 1.0


@pytest.mark.anyio
async def test_json_schema_draft7_failure():
    evaluator = JsonSchemaEvaluator()
    schema = {
        "type": "object",
        "properties": {
            "age": {"type": "integer"},
        },
        "required": ["age"],
    }
    spec = evaluator.validate_specification({"schema": schema, "draft": "draft-07"})
    invalid_data = '{"age": "thirty"}'
    res = await evaluator.evaluate(invalid_data, spec, AssertionContext())
    assert res.status == AssertionStatus.FAILED
    assert res.score == 0.0
    assert "JSON Schema validation failed with 1 error(s)" in (res.failure_message or "")
    assert "[age] 'thirty' is not of type 'integer'" in (res.failure_message or "")


@pytest.mark.anyio
async def test_json_schema_draft_2020_12_support():
    evaluator = JsonSchemaEvaluator()
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {
            "uuid": {"type": "string"},
        },
        "required": ["uuid"],
    }
    spec = evaluator.validate_specification({"schema": schema, "draft": "2020-12"})
    valid_data = '{"uuid": "123e4567-e89b-12d3-a456-426614174000"}'
    res = await evaluator.evaluate(valid_data, spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED


@pytest.mark.anyio
async def test_json_schema_unsupported_draft_produces_error():
    evaluator = JsonSchemaEvaluator()
    with pytest.raises(InvalidSpecificationError) as exc_info:
        evaluator.validate_specification(
            {
                "schema": {"type": "string"},
                "draft": "draft-04-unsupported",
            }
        )
    assert "Unsupported JSON Schema draft" in str(exc_info.value)


@pytest.mark.anyio
async def test_json_schema_malformed_schema_produces_error():
    evaluator = JsonSchemaEvaluator()
    malformed_schema = {
        "type": 12345,  # Type must be a string or array of strings in JSON Schema
    }
    with pytest.raises(InvalidSpecificationError) as exc_info:
        evaluator.validate_specification({"schema": malformed_schema})
    assert "Malformed JSON Schema definition" in str(exc_info.value)


@pytest.mark.anyio
async def test_json_schema_non_json_completion_produces_failure():
    evaluator = JsonSchemaEvaluator()
    schema = {"type": "object"}
    spec = evaluator.validate_specification({"schema": schema})
    res = await evaluator.evaluate("Not valid JSON at all", spec, AssertionContext())
    assert res.status == AssertionStatus.FAILED
    assert "Cannot validate JSON Schema: completion is not valid JSON" in (
        res.failure_message or ""
    )


@pytest.mark.anyio
async def test_json_schema_deeply_nested_json():
    evaluator = JsonSchemaEvaluator()
    schema = {
        "type": "object",
        "properties": {
            "level1": {
                "type": "object",
                "properties": {
                    "level2": {
                        "type": "object",
                        "properties": {
                            "level3": {"type": "string"},
                        },
                        "required": ["level3"],
                    }
                },
                "required": ["level2"],
            }
        },
        "required": ["level1"],
    }
    spec = evaluator.validate_specification({"schema": schema})
    data = '{"level1": {"level2": {"level3": "deep value"}}}'
    res = await evaluator.evaluate(data, spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED


# -----------------------------------------------------------------------------
# RequiredKeysEvaluator Tests
# -----------------------------------------------------------------------------


@pytest.mark.anyio
async def test_required_keys_top_level_success():
    evaluator = RequiredKeysEvaluator()
    spec = evaluator.validate_specification({"keys": ["id", "status", "data"]})
    text = '{"id": "123", "status": "active", "data": {"items": []}}'
    res = await evaluator.evaluate(text, spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED
    assert res.score == 1.0


@pytest.mark.anyio
async def test_required_keys_missing_top_level():
    evaluator = RequiredKeysEvaluator()
    spec = evaluator.validate_specification({"keys": ["id", "token"]})
    text = '{"id": "123", "status": "active"}'
    res = await evaluator.evaluate(text, spec, AssertionContext())
    assert res.status == AssertionStatus.FAILED
    assert res.score == 0.0
    assert "Missing required key(s): ['token']" in (res.failure_message or "")


@pytest.mark.anyio
async def test_required_keys_nested_paths():
    evaluator = RequiredKeysEvaluator()
    spec = evaluator.validate_specification(
        {"nested_paths": ["user.profile.email", "meta.pagination.total"]}
    )
    text = '{"user": {"profile": {"email": "user@example.com"}}, "meta": {"pagination": {"total": 50}}}'
    res = await evaluator.evaluate(text, spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED


@pytest.mark.anyio
async def test_required_keys_distinguish_null_and_empty():
    evaluator = RequiredKeysEvaluator()

    # 1. Null key with allow_null=False
    spec_no_null = evaluator.validate_specification({"keys": ["name"], "allow_null": False})
    res_null = await evaluator.evaluate('{"name": null}', spec_no_null, AssertionContext())
    assert res_null.status == AssertionStatus.FAILED
    assert "Key(s) present with null value: ['name']" in (res_null.failure_message or "")

    # 2. Null key with allow_null=True (default) -> Passes
    spec_with_null = evaluator.validate_specification({"keys": ["name"], "allow_null": True})
    res_null_pass = await evaluator.evaluate('{"name": null}', spec_with_null, AssertionContext())
    assert res_null_pass.status == AssertionStatus.PASSED

    # 3. Empty string/list with allow_empty=False -> Fails
    spec_no_empty = evaluator.validate_specification({"keys": ["items"], "allow_empty": False})
    res_empty = await evaluator.evaluate('{"items": []}', spec_no_empty, AssertionContext())
    assert res_empty.status == AssertionStatus.FAILED
    assert "Key(s) present with empty value: ['items']" in (res_empty.failure_message or "")
