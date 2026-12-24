"""Tests verifying database-level immutability triggers (SQLite)."""

import pytest
from sqlalchemy import text, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.prompt import PromptVersion
from app.schemas.prompt import (
    PromptFamilyCreate,
    PromptVersionCreate,
)
from app.services.prompt_service import PromptService


@pytest.mark.anyio
async def test_raw_sql_update_on_published_version_blocked(
    db_session: AsyncSession,
    prompt_service: PromptService,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify that direct raw SQL UPDATE bypassing Python/ORM is blocked by the database trigger."""
    family = await prompt_service.create_prompt_family(sample_family_payload)
    version = await prompt_service.create_prompt_version(family.id, sample_version_payload)
    await prompt_service.publish_prompt_version(family.id, version.version_number)

    # Execute raw SQL update directly on database connection
    raw_sql = text("UPDATE prompt_versions SET messages_template = :new_tmpl WHERE id = :ver_id")
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(
            raw_sql,
            {"new_tmpl": '[{"role": "user", "template": "Tampered"}]', "ver_id": version.id},
        )
        await db_session.commit()
    await db_session.rollback()

    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_raw_sql_delete_on_published_version_blocked(
    db_session: AsyncSession,
    prompt_service: PromptService,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify that direct raw SQL DELETE on a published version is blocked by the database trigger."""
    family = await prompt_service.create_prompt_family(sample_family_payload)
    version = await prompt_service.create_prompt_version(family.id, sample_version_payload)
    await prompt_service.publish_prompt_version(family.id, version.version_number)

    raw_delete = text("DELETE FROM prompt_versions WHERE id = :ver_id")
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(raw_delete, {"ver_id": version.id})
        await db_session.commit()
    await db_session.rollback()

    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_raw_sql_delete_on_deprecated_version_blocked(
    db_session: AsyncSession,
    prompt_service: PromptService,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify that direct raw SQL DELETE on a deprecated version is blocked by the database trigger."""
    family = await prompt_service.create_prompt_family(sample_family_payload)
    version = await prompt_service.create_prompt_version(family.id, sample_version_payload)
    await prompt_service.publish_prompt_version(family.id, version.version_number)
    await prompt_service.deprecate_prompt_version(family.id, version.version_number)

    raw_delete = text("DELETE FROM prompt_versions WHERE id = :ver_id")
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(raw_delete, {"ver_id": version.id})
        await db_session.commit()
    await db_session.rollback()

    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_raw_sql_family_delete_with_published_version_blocked(
    db_session: AsyncSession,
    prompt_service: PromptService,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify that raw SQL DELETE on prompt_families containing published versions is blocked."""
    family = await prompt_service.create_prompt_family(sample_family_payload)
    version = await prompt_service.create_prompt_version(family.id, sample_version_payload)
    await prompt_service.publish_prompt_version(family.id, version.version_number)

    raw_family_delete = text("DELETE FROM prompt_families WHERE id = :fam_id")
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(raw_family_delete, {"fam_id": family.id})
        await db_session.commit()
    await db_session.rollback()

    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_core_bulk_update_blocked_by_trigger(
    db_session: AsyncSession,
    prompt_service: PromptService,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify that SQLAlchemy Core bulk update statements are blocked by database triggers."""
    family = await prompt_service.create_prompt_family(sample_family_payload)
    version = await prompt_service.create_prompt_version(family.id, sample_version_payload)
    await prompt_service.publish_prompt_version(family.id, version.version_number)

    # Bulk update statement (bypasses ORM instance listeners)
    stmt = (
        update(PromptVersion).where(PromptVersion.id == version.id).values(version_number="9.9.9")
    )
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(stmt)
        await db_session.commit()
    await db_session.rollback()

    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


@pytest.mark.anyio
async def test_raw_sql_draft_mutations_permitted(
    db_session: AsyncSession,
    prompt_service: PromptService,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify that DRAFT versions can be modified and deleted via raw SQL without trigger interference."""
    family = await prompt_service.create_prompt_family(sample_family_payload)
    version = await prompt_service.create_prompt_version(family.id, sample_version_payload)

    # Raw SQL update on draft
    update_sql = text(
        "UPDATE prompt_versions SET change_summary = 'Direct SQL update' WHERE id = :ver_id"
    )
    await db_session.execute(update_sql, {"ver_id": version.id})
    await db_session.commit()

    # Raw SQL delete on draft
    delete_sql = text("DELETE FROM prompt_versions WHERE id = :ver_id")
    await db_session.execute(delete_sql, {"ver_id": version.id})
    await db_session.commit()


@pytest.mark.anyio
async def test_permitted_transition_to_deprecated_via_sql(
    db_session: AsyncSession,
    prompt_service: PromptService,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify that status transition PUBLISHED -> DEPRECATED via SQL is permitted if content is untouched."""
    family = await prompt_service.create_prompt_family(sample_family_payload)
    version = await prompt_service.create_prompt_version(family.id, sample_version_payload)
    await prompt_service.publish_prompt_version(family.id, version.version_number)

    # Valid status change: only status changes to DEPRECATED, content remains identical
    valid_deprecate_sql = text(
        "UPDATE prompt_versions SET status = 'DEPRECATED' WHERE id = :ver_id"
    )
    await db_session.execute(valid_deprecate_sql, {"ver_id": version.id})
    await db_session.commit()

    # After becoming DEPRECATED, no update is permitted even if status is unchanged
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(
            text("UPDATE prompt_versions SET status = 'DEPRECATED' WHERE id = :ver_id"),
            {"ver_id": version.id},
        )
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)
