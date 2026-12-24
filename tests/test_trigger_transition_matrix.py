"""Systematic verification of the complete database trigger transition matrix (direct SQL)."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
async def seed_transition_fixture(db_session: AsyncSession):
    """Seed a family and draft version for lifecycle transition tests."""
    # Insert via direct SQL to bypass Python abstractions
    await db_session.execute(
        text(
            "INSERT INTO prompt_families (id, slug, name, tags) VALUES ('pmt_trans_01', 'trans-slug', 'Trans Family', '[]')"
        )
    )
    await db_session.execute(
        text(
            "INSERT INTO prompt_versions (id, prompt_family_id, version_number, status, prompt_fingerprint, messages_template, variable_definitions, change_summary, created_at, published_at) "
            "VALUES ('ver_trans_01', 'pmt_trans_01', '1.0.0', 'DRAFT', 'PROMPT_V1:mockfp', '[{\"role\": \"user\", \"template\": \"hi\"}]', '[]', 'Initial', '2026-01-01 00:00:00', NULL)"
        )
    )
    await db_session.commit()
    return "pmt_trans_01", "ver_trans_01"


# 1. DRAFT -> DRAFT (permitted)
@pytest.mark.anyio
async def test_transition_draft_to_draft_permitted(
    db_session: AsyncSession, seed_transition_fixture
):
    _, ver_id = seed_transition_fixture
    await db_session.execute(
        text("UPDATE prompt_versions SET change_summary = 'Updated Draft' WHERE id = :id"),
        {"id": ver_id},
    )
    await db_session.commit()
    res = await db_session.execute(
        text("SELECT change_summary FROM prompt_versions WHERE id = :id"), {"id": ver_id}
    )
    assert res.scalar_one() == "Updated Draft"


# 2. DRAFT -> PUBLISHED (permitted)
@pytest.mark.anyio
async def test_transition_draft_to_published_permitted(
    db_session: AsyncSession, seed_transition_fixture
):
    _, ver_id = seed_transition_fixture
    await db_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = '2026-01-02 00:00:00' WHERE id = :id"
        ),
        {"id": ver_id},
    )
    await db_session.commit()
    res = await db_session.execute(
        text("SELECT status FROM prompt_versions WHERE id = :id"), {"id": ver_id}
    )
    assert res.scalar_one() == "PUBLISHED"


# 3. DRAFT -> DEPRECATED (rejected)
@pytest.mark.anyio
async def test_transition_draft_to_deprecated_rejected(
    db_session: AsyncSession, seed_transition_fixture
):
    _, ver_id = seed_transition_fixture
    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(
            text("UPDATE prompt_versions SET status = 'DEPRECATED' WHERE id = :id"),
            {"id": ver_id},
        )
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


# 4. PUBLISHED -> PUBLISHED in-place without content change (rejected: published is immutable in-place)
@pytest.mark.anyio
async def test_transition_published_to_published_rejected(
    db_session: AsyncSession, seed_transition_fixture
):
    _, ver_id = seed_transition_fixture
    # Move to published
    await db_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = '2026-01-02 00:00:00' WHERE id = :id"
        ),
        {"id": ver_id},
    )
    await db_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(
            text("UPDATE prompt_versions SET change_summary = 'Changed after pub' WHERE id = :id"),
            {"id": ver_id},
        )
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


# 5. PUBLISHED -> DRAFT (rejected)
@pytest.mark.anyio
async def test_transition_published_to_draft_rejected(
    db_session: AsyncSession, seed_transition_fixture
):
    _, ver_id = seed_transition_fixture
    await db_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = '2026-01-02 00:00:00' WHERE id = :id"
        ),
        {"id": ver_id},
    )
    await db_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(
            text("UPDATE prompt_versions SET status = 'DRAFT' WHERE id = :id"),
            {"id": ver_id},
        )
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


# 6. PUBLISHED -> DEPRECATED clean (permitted)
@pytest.mark.anyio
async def test_transition_published_to_deprecated_clean_permitted(
    db_session: AsyncSession, seed_transition_fixture
):
    _, ver_id = seed_transition_fixture
    await db_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = '2026-01-02 00:00:00' WHERE id = :id"
        ),
        {"id": ver_id},
    )
    await db_session.commit()

    # Clean deprecation
    await db_session.execute(
        text("UPDATE prompt_versions SET status = 'DEPRECATED' WHERE id = :id"),
        {"id": ver_id},
    )
    await db_session.commit()
    res = await db_session.execute(
        text("SELECT status FROM prompt_versions WHERE id = :id"), {"id": ver_id}
    )
    assert res.scalar_one() == "DEPRECATED"


# 7. PUBLISHED -> DEPRECATED with content tampering (rejected)
@pytest.mark.anyio
async def test_transition_published_to_deprecated_with_content_tampering_rejected(
    db_session: AsyncSession, seed_transition_fixture
):
    _, ver_id = seed_transition_fixture
    await db_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = '2026-01-02 00:00:00' WHERE id = :id"
        ),
        {"id": ver_id},
    )
    await db_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(
            text(
                "UPDATE prompt_versions SET status = 'DEPRECATED', messages_template = '[]' WHERE id = :id"
            ),
            {"id": ver_id},
        )
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


# 8. DEPRECATED -> PUBLISHED (rejected)
@pytest.mark.anyio
async def test_transition_deprecated_to_published_rejected(
    db_session: AsyncSession, seed_transition_fixture
):
    _, ver_id = seed_transition_fixture
    await db_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = '2026-01-02 00:00:00' WHERE id = :id"
        ),
        {"id": ver_id},
    )
    await db_session.execute(
        text("UPDATE prompt_versions SET status = 'DEPRECATED' WHERE id = :id"),
        {"id": ver_id},
    )
    await db_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(
            text("UPDATE prompt_versions SET status = 'PUBLISHED' WHERE id = :id"),
            {"id": ver_id},
        )
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


# 9. DEPRECATED -> DRAFT (rejected)
@pytest.mark.anyio
async def test_transition_deprecated_to_draft_rejected(
    db_session: AsyncSession, seed_transition_fixture
):
    _, ver_id = seed_transition_fixture
    await db_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = '2026-01-02 00:00:00' WHERE id = :id"
        ),
        {"id": ver_id},
    )
    await db_session.execute(
        text("UPDATE prompt_versions SET status = 'DEPRECATED' WHERE id = :id"),
        {"id": ver_id},
    )
    await db_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(
            text("UPDATE prompt_versions SET status = 'DRAFT' WHERE id = :id"),
            {"id": ver_id},
        )
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


# 10. DEPRECATED -> DEPRECATED mutation attempt (rejected)
@pytest.mark.anyio
async def test_transition_deprecated_mutation_rejected(
    db_session: AsyncSession, seed_transition_fixture
):
    _, ver_id = seed_transition_fixture
    await db_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = '2026-01-02 00:00:00' WHERE id = :id"
        ),
        {"id": ver_id},
    )
    await db_session.execute(
        text("UPDATE prompt_versions SET status = 'DEPRECATED' WHERE id = :id"),
        {"id": ver_id},
    )
    await db_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(
            text(
                "UPDATE prompt_versions SET change_summary = 'Post-deprecation change' WHERE id = :id"
            ),
            {"id": ver_id},
        )
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


# 11. DELETE on DRAFT (permitted)
@pytest.mark.anyio
async def test_delete_draft_permitted(db_session: AsyncSession, seed_transition_fixture):
    _, ver_id = seed_transition_fixture
    await db_session.execute(text("DELETE FROM prompt_versions WHERE id = :id"), {"id": ver_id})
    await db_session.commit()
    res = await db_session.execute(
        text("SELECT id FROM prompt_versions WHERE id = :id"), {"id": ver_id}
    )
    assert res.scalar_one_or_none() is None


# 12. DELETE on PUBLISHED (rejected)
@pytest.mark.anyio
async def test_delete_published_rejected(db_session: AsyncSession, seed_transition_fixture):
    _, ver_id = seed_transition_fixture
    await db_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = '2026-01-02 00:00:00' WHERE id = :id"
        ),
        {"id": ver_id},
    )
    await db_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(text("DELETE FROM prompt_versions WHERE id = :id"), {"id": ver_id})
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


# 13. DELETE on DEPRECATED (rejected)
@pytest.mark.anyio
async def test_delete_deprecated_rejected(db_session: AsyncSession, seed_transition_fixture):
    _, ver_id = seed_transition_fixture
    await db_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = '2026-01-02 00:00:00' WHERE id = :id"
        ),
        {"id": ver_id},
    )
    await db_session.execute(
        text("UPDATE prompt_versions SET status = 'DEPRECATED' WHERE id = :id"),
        {"id": ver_id},
    )
    await db_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(text("DELETE FROM prompt_versions WHERE id = :id"), {"id": ver_id})
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


# 14. CASCADE DELETE on family with PUBLISHED child (rejected)
@pytest.mark.anyio
async def test_cascade_delete_family_with_published_child_rejected(
    db_session: AsyncSession, seed_transition_fixture
):
    fam_id, ver_id = seed_transition_fixture
    await db_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = '2026-01-02 00:00:00' WHERE id = :id"
        ),
        {"id": ver_id},
    )
    await db_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(text("DELETE FROM prompt_families WHERE id = :id"), {"id": fam_id})
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


# 15. CASCADE DELETE on family with DEPRECATED child (rejected)
@pytest.mark.anyio
async def test_cascade_delete_family_with_deprecated_child_rejected(
    db_session: AsyncSession, seed_transition_fixture
):
    fam_id, ver_id = seed_transition_fixture
    await db_session.execute(
        text(
            "UPDATE prompt_versions SET status = 'PUBLISHED', published_at = '2026-01-02 00:00:00' WHERE id = :id"
        ),
        {"id": ver_id},
    )
    await db_session.execute(
        text("UPDATE prompt_versions SET status = 'DEPRECATED' WHERE id = :id"),
        {"id": ver_id},
    )
    await db_session.commit()

    with pytest.raises((IntegrityError, DBAPIError)) as exc_info:
        await db_session.execute(text("DELETE FROM prompt_families WHERE id = :id"), {"id": fam_id})
        await db_session.commit()
    await db_session.rollback()
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)


# 16. CASCADE DELETE on family with only DRAFT child (permitted)
@pytest.mark.anyio
async def test_cascade_delete_family_with_only_draft_child_permitted(
    db_session: AsyncSession, seed_transition_fixture
):
    fam_id, ver_id = seed_transition_fixture
    await db_session.execute(text("DELETE FROM prompt_families WHERE id = :id"), {"id": fam_id})
    await db_session.commit()

    res_f = await db_session.execute(
        text("SELECT id FROM prompt_families WHERE id = :id"), {"id": fam_id}
    )
    assert res_f.scalar_one_or_none() is None

    res_v = await db_session.execute(
        text("SELECT id FROM prompt_versions WHERE id = :id"), {"id": ver_id}
    )
    assert res_v.scalar_one_or_none() is None
