"""Unit tests for SQLAlchemy models PromptFamily and PromptVersion."""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.prompt import PromptFamily, PromptVersion


@pytest.mark.anyio
async def test_prompt_family_creation(db_session: AsyncSession):
    """Verify PromptFamily model attributes, prefix generation, and timestamps."""
    family = PromptFamily(
        slug="billing-assistant",
        name="Billing Assistant Prompt",
        description="Assists customers with invoice inquiries.",
        tags=["billing", "finance"],
    )
    db_session.add(family)
    await db_session.commit()
    await db_session.refresh(family)

    assert family.id.startswith("pmt_")
    assert family.slug == "billing-assistant"
    assert family.name == "Billing Assistant Prompt"
    assert family.tags == ["billing", "finance"]
    assert family.created_at is not None
    assert family.updated_at is not None


@pytest.mark.anyio
async def test_prompt_family_unique_slug_constraint(db_session: AsyncSession):
    """Verify unique slug enforcement at the database level."""
    family1 = PromptFamily(slug="unique-slug", name="Family 1")
    family2 = PromptFamily(slug="unique-slug", name="Family 2")

    db_session.add(family1)
    await db_session.commit()

    db_session.add(family2)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.anyio
async def test_prompt_version_creation(db_session: AsyncSession):
    """Verify PromptVersion creation, relations, and unique version constraint."""
    family = PromptFamily(slug="rag-qa", name="RAG QA Family")
    db_session.add(family)
    await db_session.commit()

    version = PromptVersion(
        prompt_family_id=family.id,
        version_number="1.0.0",
        status="DRAFT",
        prompt_fingerprint="PROMPT_V1:mockfingerprint123",
        messages_template=[{"role": "user", "template": "Hello {{ name }}"}],
        variable_definitions=[{"name": "name", "type": "string", "is_required": True}],
        change_summary="First draft",
    )
    db_session.add(version)
    await db_session.commit()
    await db_session.refresh(version)

    assert version.id.startswith("ver_")
    assert version.prompt_family_id == family.id
    assert version.version_number == "1.0.0"
    assert version.status == "DRAFT"
    assert version.published_at is None

    # Test duplicate version in same family
    duplicate_version = PromptVersion(
        prompt_family_id=family.id,
        version_number="1.0.0",
        status="DRAFT",
        prompt_fingerprint="PROMPT_V1:mockfingerprint456",
        messages_template=[{"role": "user", "template": "Hi {{ name }}"}],
        variable_definitions=[{"name": "name", "type": "string", "is_required": True}],
    )
    db_session.add(duplicate_version)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.anyio
async def test_prompt_family_cascade_deletion_on_drafts(db_session: AsyncSession):
    """Verify cascading delete on PromptFamily deletes associated draft versions."""
    family = PromptFamily(slug="temp-family", name="Temporary Family")
    db_session.add(family)
    await db_session.commit()

    version = PromptVersion(
        prompt_family_id=family.id,
        version_number="0.1.0",
        status="DRAFT",
        prompt_fingerprint="PROMPT_V1:testfingerprint",
        messages_template=[{"role": "user", "template": "Test"}],
        variable_definitions=[],
    )
    db_session.add(version)
    await db_session.commit()

    # Delete family
    await db_session.delete(family)
    await db_session.commit()

    # Verify version is also deleted
    result = await db_session.execute(select(PromptVersion).where(PromptVersion.id == version.id))
    assert result.scalar_one_or_none() is None
