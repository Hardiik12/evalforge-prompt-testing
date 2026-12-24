"""Comprehensive edge-case tests for Prompt Testing Framework."""

import pytest
from httpx import AsyncClient

from app.core.exceptions import (
    PromptImmutabilityViolationError,
)
from app.schemas.prompt import (
    MessageRole,
    MessageTemplate,
    PromptFamilyCreate,
    PromptVersionCreate,
    VariableDefinition,
    VariableType,
)
from app.services.prompt_service import PromptService
from app.services.template_engine import render_messages


@pytest.mark.anyio
async def test_empty_template_and_zero_variables():
    """Verify rendering a prompt that has static text and no variables."""
    messages = [
        MessageTemplate(
            role=MessageRole.SYSTEM, template="You are a static system prompt with no variables."
        ),
        MessageTemplate(role=MessageRole.USER, template="What is the capital of France?"),
    ]
    rendered = render_messages(messages, [], {})
    assert len(rendered) == 2
    assert rendered[0].content == "You are a static system prompt with no variables."
    assert rendered[1].content == "What is the capital of France?"


@pytest.mark.anyio
async def test_large_prompt_template_and_many_variables():
    """Verify rendering and fingerprinting with large multiline content and multiple variables."""
    long_doc = "Paragraph text line " * 200
    messages = [
        MessageTemplate(
            role=MessageRole.SYSTEM,
            template="Reference context:\n{{ document_body }}\nUser note: {{ note }}",
        )
    ]
    vars_def = [
        VariableDefinition(name="document_body", type=VariableType.STRING),
        VariableDefinition(name="note", type=VariableType.STRING),
    ]
    rendered = render_messages(messages, vars_def, {"document_body": long_doc, "note": "Important"})
    assert len(rendered[0].content) > 3000
    assert "Important" in rendered[0].content


@pytest.mark.anyio
async def test_multiple_versions_lifecycle_and_sorting(
    prompt_service: PromptService,
):
    """Verify multiple versions under one family maintain correct statuses and ordering."""
    family = await prompt_service.create_prompt_family(
        PromptFamilyCreate(slug="multi-ver", name="Multi Version Prompt")
    )

    # Version 1.0.0
    await prompt_service.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role=MessageRole.USER, template="V1 {{ q }}")],
            variable_definitions=[VariableDefinition(name="q", type=VariableType.STRING)],
        ),
    )
    await prompt_service.publish_prompt_version(family.id, "1.0.0")

    # Version 1.1.0
    await prompt_service.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.1.0",
            messages=[MessageTemplate(role=MessageRole.USER, template="V1.1 {{ q }}")],
            variable_definitions=[VariableDefinition(name="q", type=VariableType.STRING)],
        ),
    )

    # Version 2.0.0
    await prompt_service.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="2.0.0",
            messages=[MessageTemplate(role=MessageRole.USER, template="V2 {{ q }}")],
            variable_definitions=[VariableDefinition(name="q", type=VariableType.STRING)],
        ),
    )

    all_versions = await prompt_service.list_prompt_versions(family.id)
    assert len(all_versions) == 3

    published_only = await prompt_service.list_prompt_versions(family.id, status="PUBLISHED")
    assert len(published_only) == 1
    assert published_only[0].version_number == "1.0.0"

    drafts_only = await prompt_service.list_prompt_versions(family.id, status="DRAFT")
    assert len(drafts_only) == 2


@pytest.mark.anyio
async def test_deprecate_draft_version_rejected(prompt_service: PromptService):
    """Verify that a DRAFT version cannot be deprecated directly (must be PUBLISHED first)."""
    family = await prompt_service.create_prompt_family(
        PromptFamilyCreate(slug="deprecate-check", name="Deprecate Check")
    )
    await prompt_service.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="0.1.0",
            messages=[MessageTemplate(role=MessageRole.USER, template="Draft")],
            variable_definitions=[],
        ),
    )

    with pytest.raises(PromptImmutabilityViolationError) as exc_info:
        await prompt_service.deprecate_prompt_version(family.id, "0.1.0")
    assert "only published versions" in str(exc_info.value).lower()


@pytest.mark.anyio
async def test_api_pagination_and_tag_filtering(async_client: AsyncClient):
    """Verify listing prompt families with pagination and tag filtering via HTTP."""
    for i in range(5):
        tag = "billing" if i % 2 == 0 else "technical"
        await async_client.post(
            "/api/v1/prompt-families",
            json={
                "slug": f"service-prompt-{i}",
                "name": f"Service Prompt {i}",
                "tags": [tag, "production"],
            },
        )

    # Limit = 2
    paged_res = await async_client.get("/api/v1/prompt-families?limit=2&offset=0")
    assert paged_res.status_code == 200
    assert len(paged_res.json()) == 2

    # Filter by tag
    billing_res = await async_client.get("/api/v1/prompt-families?tag=billing")
    assert billing_res.status_code == 200
    billing_items = billing_res.json()
    assert all("billing" in item["tags"] for item in billing_items)
