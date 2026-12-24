"""Specialized test suite validating prompt immutability guarantees across service and ORM layers."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import PromptImmutabilityViolationError
from app.db.models.prompt import PromptVersion
from app.schemas.prompt import (
    PromptFamilyCreate,
    PromptVersionCreate,
    PromptVersionUpdate,
)
from app.services.prompt_service import PromptService


@pytest.mark.anyio
async def test_service_level_immutability_enforcement(
    prompt_service: PromptService,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify that PromptService blocks updates and deletes on published and deprecated versions."""
    family = await prompt_service.create_prompt_family(sample_family_payload)
    version = await prompt_service.create_prompt_version(family.id, sample_version_payload)

    # Publish version
    await prompt_service.publish_prompt_version(family.id, version.version_number)

    # 1. Reject update on published version
    with pytest.raises(PromptImmutabilityViolationError) as exc_info:
        await prompt_service.update_prompt_version(
            family.id,
            version.version_number,
            PromptVersionUpdate(change_summary="Illegal update"),
        )
    assert "immutable" in str(exc_info.value).lower()

    # 2. Reject delete on published version
    with pytest.raises(PromptImmutabilityViolationError) as exc_info:
        await prompt_service.delete_prompt_version(family.id, version.version_number)
    assert "immutable" in str(exc_info.value).lower()

    # 3. Reject family deletion if it contains published versions
    with pytest.raises(PromptImmutabilityViolationError) as exc_info:
        await prompt_service.delete_prompt_family(family.id)
    assert "contains published" in str(exc_info.value).lower()

    # 4. Deprecate and verify that deprecated versions cannot be updated or deleted
    await prompt_service.deprecate_prompt_version(family.id, version.version_number)

    with pytest.raises(PromptImmutabilityViolationError):
        await prompt_service.update_prompt_version(
            family.id,
            version.version_number,
            PromptVersionUpdate(change_summary="Illegal update on deprecated"),
        )

    with pytest.raises(PromptImmutabilityViolationError):
        await prompt_service.delete_prompt_version(family.id, version.version_number)


@pytest.mark.anyio
async def test_orm_event_hook_immutability_on_direct_update(
    db_session: AsyncSession,
    prompt_service: PromptService,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify that SQLAlchemy event listeners reject direct ORM flush updates to published prompts."""
    family = await prompt_service.create_prompt_family(sample_family_payload)
    version = await prompt_service.create_prompt_version(family.id, sample_version_payload)
    await prompt_service.publish_prompt_version(family.id, version.version_number)

    # Attempt direct in-memory mutation on the ORM object and flush
    stmt = select(PromptVersion).where(PromptVersion.id == version.id)
    res = await db_session.execute(stmt)
    orm_version = res.scalar_one()

    # Attempt modifying template content directly
    orm_version.messages_template = [{"role": "user", "template": "Tampered content"}]

    with pytest.raises(PromptImmutabilityViolationError) as exc_info:
        await db_session.flush()
    assert "immutable" in str(exc_info.value).lower()
    await db_session.rollback()


@pytest.mark.anyio
async def test_orm_event_hook_immutability_on_direct_delete(
    db_session: AsyncSession,
    prompt_service: PromptService,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify that SQLAlchemy event listeners reject direct ORM session.delete() on published prompts."""
    family = await prompt_service.create_prompt_family(sample_family_payload)
    version = await prompt_service.create_prompt_version(family.id, sample_version_payload)
    await prompt_service.publish_prompt_version(family.id, version.version_number)

    stmt = select(PromptVersion).where(PromptVersion.id == version.id)
    res = await db_session.execute(stmt)
    orm_version = res.scalar_one()

    # Attempt deleting the published entity directly through session.delete()
    await db_session.delete(orm_version)

    with pytest.raises(PromptImmutabilityViolationError) as exc_info:
        await db_session.flush()
    assert "immutable" in str(exc_info.value).lower()
    await db_session.rollback()
