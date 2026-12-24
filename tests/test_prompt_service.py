"""Integration tests for PromptService domain logic."""

import pytest

from app.core.exceptions import (
    PromptFamilyNotFoundError,
    PromptImmutabilityViolationError,
    PromptSlugAlreadyExistsError,
    PromptVersionAlreadyExistsError,
)
from app.schemas.prompt import (
    PromptFamilyCreate,
    PromptFamilyUpdate,
    PromptStatus,
    PromptVersionCreate,
    PromptVersionUpdate,
)
from app.services.prompt_service import PromptService


@pytest.mark.anyio
async def test_prompt_family_service_crud(prompt_service: PromptService):
    """Test full PromptFamily lifecycle via PromptService."""
    create_payload = PromptFamilyCreate(
        slug="financial-summarizer",
        name="Financial Summarizer",
        description="Generates concise quarterly financial earnings summaries.",
        tags=["finance", "summarization"],
    )
    family = await prompt_service.create_prompt_family(create_payload)
    assert family.id.startswith("pmt_")
    assert family.slug == "financial-summarizer"

    # Slug conflict
    with pytest.raises(PromptSlugAlreadyExistsError):
        await prompt_service.create_prompt_family(create_payload)

    # Get by ID and by Slug
    fetched_by_id = await prompt_service.get_prompt_family(family.id)
    assert fetched_by_id.slug == family.slug

    fetched_by_slug = await prompt_service.get_prompt_family(family.slug)
    assert fetched_by_slug.id == family.id

    # List with search and tag
    families = await prompt_service.list_prompt_families(search="financial", tag="finance")
    assert len(families) == 1
    assert families[0].id == family.id

    # Update metadata
    updated = await prompt_service.update_prompt_family(
        family.id,
        PromptFamilyUpdate(name="Financial Summarizer V2", tags=["finance", "v2"]),
    )
    assert updated.name == "Financial Summarizer V2"
    assert updated.tags == ["finance", "v2"]

    # Delete family
    await prompt_service.delete_prompt_family(family.id)
    with pytest.raises(PromptFamilyNotFoundError):
        await prompt_service.get_prompt_family(family.id)


@pytest.mark.anyio
async def test_prompt_version_service_lifecycle(
    prompt_service: PromptService,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Test version creation, updating draft, publishing, deprecating, and immutability."""
    family = await prompt_service.create_prompt_family(sample_family_payload)

    # Create draft version 1.0.0
    v1 = await prompt_service.create_prompt_version(family.id, sample_version_payload)
    assert v1.version_number == "1.0.0"
    assert v1.status == PromptStatus.DRAFT.value
    assert v1.published_at is None
    assert v1.prompt_fingerprint.startswith("PROMPT_V1:")

    # Duplicate version number error
    with pytest.raises(PromptVersionAlreadyExistsError):
        await prompt_service.create_prompt_version(family.id, sample_version_payload)

    # Update draft version
    updated_draft = await prompt_service.update_prompt_version(
        family.id,
        "1.0.0",
        PromptVersionUpdate(change_summary="Updated change summary for draft"),
    )
    assert updated_draft.change_summary == "Updated change summary for draft"

    # Publish version 1.0.0
    published = await prompt_service.publish_prompt_version(family.id, "1.0.0")
    assert published.status == PromptStatus.PUBLISHED.value
    assert published.published_at is not None

    # Cannot publish again
    with pytest.raises(PromptImmutabilityViolationError):
        await prompt_service.publish_prompt_version(family.id, "1.0.0")

    # Cannot update published version
    with pytest.raises(PromptImmutabilityViolationError):
        await prompt_service.update_prompt_version(
            family.id,
            "1.0.0",
            PromptVersionUpdate(change_summary="Illegal update"),
        )

    # Deprecate version 1.0.0
    deprecated = await prompt_service.deprecate_prompt_version(family.id, "1.0.0")
    assert deprecated.status == PromptStatus.DEPRECATED.value

    # Deprecating again is idempotent
    dep2 = await prompt_service.deprecate_prompt_version(family.id, "1.0.0")
    assert dep2.status == PromptStatus.DEPRECATED.value


@pytest.mark.anyio
async def test_prompt_service_render_and_validation(
    prompt_service: PromptService,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Test prompt rendering and variable validation via PromptService."""
    family = await prompt_service.create_prompt_family(sample_family_payload)
    version = await prompt_service.create_prompt_version(family.id, sample_version_payload)

    # Test variable validation endpoint
    valid_res = await prompt_service.validate_variables(
        family.id,
        version.version_number,
        {"customer_query": "Double charged on my card", "customer_tier": "gold"},
    )
    assert valid_res.is_valid is True
    assert len(valid_res.errors) == 0

    # Test invalid variable validation (missing required variable)
    invalid_res = await prompt_service.validate_variables(
        family.id,
        version.version_number,
        {"customer_tier": "gold"},
    )
    assert invalid_res.is_valid is False
    assert len(invalid_res.errors) > 0

    # Test render
    render_res = await prompt_service.render_prompt_version(
        family.id,
        version.version_number,
        {"customer_query": "Double charged on card", "is_urgent": True},
    )
    assert len(render_res.rendered_messages) == 2
    assert "Double charged on card" in render_res.rendered_messages[1].content
    assert "Escalate: true" in render_res.rendered_messages[1].content
    assert render_res.estimated_tokens > 0
    assert render_res.prompt_fingerprint == version.prompt_fingerprint
