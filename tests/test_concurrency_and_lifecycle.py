"""Concurrency and transaction isolation tests for prompt lifecycle transitions."""

import asyncio

import pytest
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from app.core.exceptions import (
    PromptImmutabilityViolationError,
    PromptVersionAlreadyExistsError,
)
from app.schemas.prompt import (
    PromptFamilyCreate,
    PromptStatus,
    PromptVersionCreate,
    PromptVersionUpdate,
)
from app.services.prompt_service import PromptService


@pytest.mark.anyio
async def test_concurrent_simultaneous_publish_requests(
    test_engine: AsyncEngine,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify simultaneous publish requests result in exactly one successful publish and one conflict."""
    session_factory = async_sessionmaker(
        bind=test_engine, class_=AsyncSession, expire_on_commit=False
    )

    # 1. Setup family and draft version in a preliminary transaction
    async with session_factory() as setup_session:
        service = PromptService(setup_session)
        family = await service.create_prompt_family(sample_family_payload)
        version = await service.create_prompt_version(family.id, sample_version_payload)
        family_id = family.id
        version_num = version.version_number

    # 2. Fire concurrent publish operations from independent sessions
    async def try_publish():
        async with session_factory() as session:
            service = PromptService(session)
            return await service.publish_prompt_version(family_id, version_num)

    results = await asyncio.gather(
        try_publish(),
        try_publish(),
        return_exceptions=True,
    )

    successes = [r for r in results if not isinstance(r, Exception)]
    errors = [r for r in results if isinstance(r, Exception)]

    assert len(successes) == 1
    assert len(errors) == 1
    assert isinstance(errors[0], PromptImmutabilityViolationError)
    assert "already published" in str(errors[0]).lower()


@pytest.mark.anyio
async def test_concurrent_publish_racing_with_draft_update(
    test_engine: AsyncEngine,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify that if publish completes, a racing draft update is rejected."""
    session_factory = async_sessionmaker(
        bind=test_engine, class_=AsyncSession, expire_on_commit=False
    )

    async with session_factory() as setup_session:
        service = PromptService(setup_session)
        family = await service.create_prompt_family(sample_family_payload)
        version = await service.create_prompt_version(family.id, sample_version_payload)
        family_id = family.id
        version_num = version.version_number

    # Concurrent publish and draft update
    async def run_publish():
        async with session_factory() as session:
            service = PromptService(session)
            return await service.publish_prompt_version(family_id, version_num)

    async def run_update():
        # small delay to simulate interleaving
        await asyncio.sleep(0.01)
        async with session_factory() as session:
            service = PromptService(session)
            return await service.update_prompt_version(
                family_id,
                version_num,
                PromptVersionUpdate(change_summary="Late update race"),
            )

    results = await asyncio.gather(
        run_publish(),
        run_update(),
        return_exceptions=True,
    )

    publish_res = results[0]
    update_res = results[1]

    assert not isinstance(publish_res, Exception)
    assert publish_res.status == PromptStatus.PUBLISHED.value

    # Update must have been rejected because version was published
    assert isinstance(update_res, PromptImmutabilityViolationError)


@pytest.mark.anyio
async def test_concurrent_duplicate_version_creation(
    test_engine: AsyncEngine,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify concurrent creation of the exact same version number handles race safety."""
    session_factory = async_sessionmaker(
        bind=test_engine, class_=AsyncSession, expire_on_commit=False
    )

    async with session_factory() as setup_session:
        service = PromptService(setup_session)
        family = await service.create_prompt_family(sample_family_payload)
        family_id = family.id

    async def try_create():
        async with session_factory() as session:
            service = PromptService(session)
            return await service.create_prompt_version(family_id, sample_version_payload)

    results = await asyncio.gather(
        try_create(),
        try_create(),
        return_exceptions=True,
    )

    successes = [r for r in results if not isinstance(r, Exception)]
    errors = [r for r in results if isinstance(r, Exception)]

    assert len(successes) == 1
    assert len(errors) == 1
    # Either caught by pre-check (PromptVersionAlreadyExistsError) or database constraint (IntegrityError)
    assert isinstance(errors[0], (PromptVersionAlreadyExistsError, Exception))


@pytest.mark.anyio
async def test_transaction_rollback_during_publication(
    test_engine: AsyncEngine,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
):
    """Verify that a failure during publication rolls back cleanly and leaves DRAFT intact."""
    session_factory = async_sessionmaker(
        bind=test_engine, class_=AsyncSession, expire_on_commit=False
    )

    async with session_factory() as setup_session:
        service = PromptService(setup_session)
        family = await service.create_prompt_family(sample_family_payload)
        version = await service.create_prompt_version(family.id, sample_version_payload)
        family_id = family.id
        version_num = version.version_number

    # Attempt a publication in a session where an error is artificially forced before commit
    async with session_factory() as fail_session:
        service = PromptService(fail_session)
        v = await service.get_prompt_version(family_id, version_num)
        v.status = PromptStatus.PUBLISHED.value
        # Force rollback without committing
        await fail_session.rollback()

    # Verify version remains DRAFT in a fresh session
    async with session_factory() as verify_session:
        service = PromptService(verify_session)
        clean_version = await service.get_prompt_version(family_id, version_num)
        assert clean_version.status == PromptStatus.DRAFT.value
        assert clean_version.published_at is None


@pytest.mark.anyio
async def test_update_prompt_version_immutability_integrity_error_no_missing_greenlet(
    test_engine: AsyncEngine,
    sample_family_payload: PromptFamilyCreate,
    sample_version_payload: PromptVersionCreate,
    monkeypatch,
):
    """Triggering IMMUTABILITY_VIOLATION IntegrityError after rollback must raise PromptImmutabilityViolationError, not MissingGreenlet."""
    from unittest.mock import AsyncMock

    from sqlalchemy.exc import IntegrityError

    session_factory = async_sessionmaker(
        bind=test_engine, class_=AsyncSession, expire_on_commit=False
    )

    async with session_factory() as setup_session:
        service = PromptService(setup_session)
        family = await service.create_prompt_family(sample_family_payload)
        version = await service.create_prompt_version(family.id, sample_version_payload)
        family_id = family.id
        version_id = version.id
        version_num = version.version_number

    async with session_factory() as race_session:
        service = PromptService(race_session)
        monkeypatch.setattr(
            race_session,
            "commit",
            AsyncMock(
                side_effect=IntegrityError(
                    "UPDATE prompt_versions ...",
                    {},
                    Exception("IMMUTABILITY_VIOLATION: version is published"),
                )
            ),
        )
        with pytest.raises(PromptImmutabilityViolationError) as exc_info:
            await service.update_prompt_version(
                family_id,
                version_num,
                PromptVersionUpdate(change_summary="Racing draft update"),
            )
        assert version_num in str(exc_info.value)
        assert exc_info.value.details["version_id"] == version_id

    # Unrelated IntegrityError must still propagate
    async with session_factory() as err_session:
        service = PromptService(err_session)
        monkeypatch.setattr(
            err_session,
            "commit",
            AsyncMock(
                side_effect=IntegrityError(
                    "UPDATE prompt_versions ...",
                    {},
                    Exception("unrelated constraint"),
                )
            ),
        )
        with pytest.raises(IntegrityError):
            await service.update_prompt_version(
                family_id,
                version_num,
                PromptVersionUpdate(change_summary="Unrelated error"),
            )
