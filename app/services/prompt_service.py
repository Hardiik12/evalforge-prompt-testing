"""Prompt Service managing lifecycle, persistence, immutability, and rendering."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import (
    PromptFamilyNotFoundError,
    PromptImmutabilityViolationError,
    PromptSlugAlreadyExistsError,
    PromptVersionAlreadyExistsError,
    PromptVersionNotFoundError,
)
from app.db.models.prompt import PromptFamily, PromptVersion
from app.schemas.prompt import (
    MessageTemplate,
    PromptFamilyCreate,
    PromptFamilyUpdate,
    PromptStatus,
    PromptVersionCreate,
    PromptVersionUpdate,
    RenderResponse,
    VariableDefinition,
    VariableValidationResponse,
)
from app.services.fingerprint_service import compute_prompt_fingerprint
from app.services.template_engine import (
    estimate_tokens,
    render_messages,
    validate_and_resolve_variables,
    validate_variable_definitions_coverage,
)


class PromptService:
    """Core domain service for Prompt Families and Prompt Versions."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # -------------------------------------------------------------------------
    # Prompt Families
    # -------------------------------------------------------------------------

    async def create_prompt_family(self, payload: PromptFamilyCreate) -> PromptFamily:
        """Create a new prompt family entity."""
        # Check slug uniqueness
        stmt = select(PromptFamily).where(PromptFamily.slug == payload.slug)
        result = await self.session.execute(stmt)
        if result.scalar_one_or_none() is not None:
            raise PromptSlugAlreadyExistsError(
                f"Prompt family with slug '{payload.slug}' already exists.",
                details={"slug": payload.slug},
            )

        family = PromptFamily(
            slug=payload.slug,
            name=payload.name,
            description=payload.description,
            tags=payload.tags,
        )
        self.session.add(family)
        await self.session.commit()
        await self.session.refresh(family)
        return family

    async def get_prompt_family(self, family_id_or_slug: str) -> PromptFamily:
        """Retrieve a prompt family by its prefixed ID or slug."""
        stmt = (
            select(PromptFamily)
            .options(selectinload(PromptFamily.versions))
            .where(
                (PromptFamily.id == family_id_or_slug) | (PromptFamily.slug == family_id_or_slug)
            )
        )
        result = await self.session.execute(stmt)
        family = result.scalar_one_or_none()
        if family is None:
            raise PromptFamilyNotFoundError(
                f"Prompt family '{family_id_or_slug}' not found.",
                details={"family_identifier": family_id_or_slug},
            )
        return family

    async def list_prompt_families(
        self,
        tag: str | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[PromptFamily]:
        """List prompt families with optional tag filtering and pagination."""
        stmt = (
            select(PromptFamily)
            .options(selectinload(PromptFamily.versions))
            .order_by(PromptFamily.name.asc())
        )

        if search:
            search_term = f"%{search.strip()}%"
            stmt = stmt.where(
                (PromptFamily.name.ilike(search_term))
                | (PromptFamily.slug.ilike(search_term))
                | (PromptFamily.description.ilike(search_term))
            )

        stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        families = list(result.scalars().all())

        if tag:
            tag_clean = tag.strip().lower()
            families = [
                f for f in families if any(str(t).lower() == tag_clean for t in (f.tags or []))
            ]

        return families

    async def update_prompt_family(
        self, family_id_or_slug: str, payload: PromptFamilyUpdate
    ) -> PromptFamily:
        """Update metadata on an existing prompt family."""
        family = await self.get_prompt_family(family_id_or_slug)

        if payload.name is not None:
            family.name = payload.name
        if payload.description is not None:
            family.description = payload.description
        if payload.tags is not None:
            family.tags = payload.tags

        await self.session.commit()
        await self.session.refresh(family)
        return family

    async def delete_prompt_family(self, family_id_or_slug: str) -> None:
        """Delete a prompt family and its draft versions. Rejects if any version is PUBLISHED."""
        family = await self.get_prompt_family(family_id_or_slug)

        # Check for published or deprecated versions directly from database
        stmt = select(PromptVersion).where(
            PromptVersion.prompt_family_id == family.id,
            PromptVersion.status.in_([PromptStatus.PUBLISHED.value, PromptStatus.DEPRECATED.value]),
        )
        result = await self.session.execute(stmt)
        if result.scalars().first() is not None:
            raise PromptImmutabilityViolationError(
                f"Cannot delete prompt family '{family.id}' ({family.slug}): it contains PUBLISHED prompt versions.",
                details={"family_id": family.id, "slug": family.slug},
            )

        await self.session.delete(family)
        await self.session.commit()

    # -------------------------------------------------------------------------
    # Prompt Versions
    # -------------------------------------------------------------------------

    async def create_prompt_version(
        self,
        family_id_or_slug: str,
        payload: PromptVersionCreate,
    ) -> PromptVersion:
        """Create a new DRAFT prompt version under the specified prompt family."""
        family = await self.get_prompt_family(family_id_or_slug)

        # Check for existing version number in this family
        stmt = select(PromptVersion).where(
            PromptVersion.prompt_family_id == family.id,
            PromptVersion.version_number == payload.version_number,
        )
        result = await self.session.execute(stmt)
        if result.scalar_one_or_none() is not None:
            raise PromptVersionAlreadyExistsError(
                f"Version '{payload.version_number}' already exists in prompt family '{family.slug}'.",
                details={"family_id": family.id, "version_number": payload.version_number},
            )

        # Validate template placeholder coverage against variable definitions
        validate_variable_definitions_coverage(payload.messages, payload.variable_definitions)

        # Compute deterministic fingerprint
        fingerprint = compute_prompt_fingerprint(payload.messages, payload.variable_definitions)

        # Serialize messages and variables to JSON-compatible structures
        messages_json = [m.model_dump() for m in payload.messages]
        variables_json = [v.model_dump() for v in payload.variable_definitions]

        version = PromptVersion(
            prompt_family_id=family.id,
            version_number=payload.version_number,
            status=PromptStatus.DRAFT.value,
            prompt_fingerprint=fingerprint,
            messages_template=messages_json,
            variable_definitions=variables_json,
            change_summary=payload.change_summary,
        )
        self.session.add(version)
        await self.session.commit()
        await self.session.refresh(version)
        return version

    async def get_prompt_version(
        self, family_id_or_slug: str, version_number_or_id: str
    ) -> PromptVersion:
        """Retrieve a specific prompt version by version string or primary key ID."""
        family = await self.get_prompt_family(family_id_or_slug)

        stmt = select(PromptVersion).where(
            PromptVersion.prompt_family_id == family.id,
            (PromptVersion.version_number == version_number_or_id)
            | (PromptVersion.id == version_number_or_id),
        )
        result = await self.session.execute(stmt)
        version = result.scalar_one_or_none()
        if version is None:
            raise PromptVersionNotFoundError(
                f"Prompt version '{version_number_or_id}' not found in family '{family.slug}'.",
                details={"family_id": family.id, "version": version_number_or_id},
            )
        return version

    async def list_prompt_versions(
        self,
        family_id_or_slug: str,
        status: str | None = None,
    ) -> list[PromptVersion]:
        """List all versions under a prompt family, optionally filtered by status."""
        family = await self.get_prompt_family(family_id_or_slug)

        stmt = (
            select(PromptVersion)
            .where(PromptVersion.prompt_family_id == family.id)
            .order_by(PromptVersion.created_at.desc())
        )
        if status:
            stmt = stmt.where(PromptVersion.status == status.upper())

        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def update_prompt_version(
        self,
        family_id_or_slug: str,
        version_number_or_id: str,
        payload: PromptVersionUpdate,
    ) -> PromptVersion:
        """Update an existing DRAFT prompt version. Rejects if PUBLISHED or DEPRECATED."""
        family = await self.get_prompt_family(family_id_or_slug)

        stmt = (
            select(PromptVersion)
            .where(
                PromptVersion.prompt_family_id == family.id,
                (PromptVersion.version_number == version_number_or_id)
                | (PromptVersion.id == version_number_or_id),
            )
            .with_for_update()
        )
        result = await self.session.execute(stmt)
        version = result.scalar_one_or_none()
        if version is None:
            raise PromptVersionNotFoundError(
                f"Prompt version '{version_number_or_id}' not found in family '{family.slug}'.",
                details={"family_id": family.id, "version": version_number_or_id},
            )

        if version.status in (PromptStatus.PUBLISHED.value, PromptStatus.DEPRECATED.value):
            raise PromptImmutabilityViolationError(
                f"Cannot update prompt version '{version.version_number}': version is {version.status} and immutable.",
                details={"version_id": version.id, "status": version.status},
            )

        if payload.change_summary is not None:
            version.change_summary = payload.change_summary

        messages = (
            payload.messages
            if payload.messages is not None
            else [MessageTemplate(**m) for m in version.messages_template]
        )
        variables = (
            payload.variable_definitions
            if payload.variable_definitions is not None
            else [VariableDefinition(**v) for v in version.variable_definitions]
        )

        # Verify coverage
        validate_variable_definitions_coverage(messages, variables)

        # Capture scalar values before commit so post-rollback error handling
        # never accesses expired ORM attributes on an AsyncSession.
        version_id = version.id
        version_number = version.version_number

        # Recompute fingerprint
        version.prompt_fingerprint = compute_prompt_fingerprint(messages, variables)
        version.messages_template = [m.model_dump() for m in messages]
        version.variable_definitions = [v.model_dump() for v in variables]

        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            if "IMMUTABILITY_VIOLATION" in str(exc):
                raise PromptImmutabilityViolationError(
                    f"Cannot update prompt version '{version_number}': "
                    "version became immutable during concurrent publication.",
                    details={"version_id": version_id},
                ) from exc
            raise
        await self.session.refresh(version)
        return version

    async def publish_prompt_version(
        self,
        family_id_or_slug: str,
        version_number_or_id: str,
    ) -> PromptVersion:
        """Publish a DRAFT prompt version using atomic conditional update for race safety."""
        await self.get_prompt_family(family_id_or_slug)

        # Retrieve current version to validate content and schema before publishing
        version = await self.get_prompt_version(family_id_or_slug, version_number_or_id)

        if version.status == PromptStatus.PUBLISHED.value:
            raise PromptImmutabilityViolationError(
                f"Prompt version '{version.version_number}' is already PUBLISHED.",
                details={"version_id": version.id, "status": version.status},
            )
        if version.status == PromptStatus.DEPRECATED.value:
            raise PromptImmutabilityViolationError(
                f"Cannot publish deprecated prompt version '{version.version_number}'.",
                details={"version_id": version.id, "status": version.status},
            )

        # Final coverage validation
        validate_variable_definitions_coverage(
            version.messages_template,
            version.variable_definitions,
        )

        # Recompute and verify fingerprint
        fingerprint = compute_prompt_fingerprint(
            version.messages_template,
            version.variable_definitions,
        )
        now_utc = datetime.now(UTC)

        # Atomic conditional update: update ONLY IF status is still DRAFT
        stmt = (
            update(PromptVersion)
            .where(
                PromptVersion.id == version.id,
                PromptVersion.status == PromptStatus.DRAFT.value,
            )
            .values(
                status=PromptStatus.PUBLISHED.value,
                published_at=now_utc,
                prompt_fingerprint=fingerprint,
            )
        )
        res = await self.session.execute(stmt)

        if res.rowcount == 0:
            # Another concurrent transaction changed the status first
            await self.session.rollback()
            fresh = await self.get_prompt_version(family_id_or_slug, version_number_or_id)
            raise PromptImmutabilityViolationError(
                f"Prompt version '{fresh.version_number}' is already {fresh.status}.",
                details={"version_id": fresh.id, "status": fresh.status},
            )

        await self.session.commit()
        await self.session.refresh(version)
        return version

    async def deprecate_prompt_version(
        self,
        family_id_or_slug: str,
        version_number_or_id: str,
    ) -> PromptVersion:
        """Mark a PUBLISHED prompt version as DEPRECATED using atomic conditional update."""
        await self.get_prompt_family(family_id_or_slug)
        version = await self.get_prompt_version(family_id_or_slug, version_number_or_id)

        if version.status == PromptStatus.DEPRECATED.value:
            return version

        if version.status != PromptStatus.PUBLISHED.value:
            raise PromptImmutabilityViolationError(
                f"Cannot deprecate version in status '{version.status}'. Only PUBLISHED versions can be deprecated.",
                details={"version_id": version.id, "status": version.status},
            )

        # Atomic conditional update: update ONLY IF status is still PUBLISHED
        stmt = (
            update(PromptVersion)
            .where(
                PromptVersion.id == version.id,
                PromptVersion.status == PromptStatus.PUBLISHED.value,
            )
            .values(status=PromptStatus.DEPRECATED.value)
        )
        res = await self.session.execute(stmt)

        if res.rowcount == 0:
            await self.session.rollback()
            fresh = await self.get_prompt_version(family_id_or_slug, version_number_or_id)
            if fresh.status == PromptStatus.DEPRECATED.value:
                return fresh
            raise PromptImmutabilityViolationError(
                f"Cannot deprecate version: current status is '{fresh.status}'.",
                details={"version_id": fresh.id, "status": fresh.status},
            )

        await self.session.commit()
        await self.session.refresh(version)
        return version

    async def delete_prompt_version(
        self,
        family_id_or_slug: str,
        version_number_or_id: str,
    ) -> None:
        """Delete a prompt version. Permitted only if DRAFT."""
        version = await self.get_prompt_version(family_id_or_slug, version_number_or_id)

        if version.status in (PromptStatus.PUBLISHED.value, PromptStatus.DEPRECATED.value):
            raise PromptImmutabilityViolationError(
                f"Cannot delete prompt version '{version.version_number}': version is {version.status} and permanently immutable.",
                details={"version_id": version.id, "status": version.status},
            )

        await self.session.delete(version)
        await self.session.commit()

    # -------------------------------------------------------------------------
    # Rendering & Validation
    # -------------------------------------------------------------------------

    async def render_prompt_version(
        self,
        family_id_or_slug: str,
        version_number_or_id: str,
        variables: dict[str, Any],
    ) -> RenderResponse:
        """Render prompt version messages with provided variable values."""
        version = await self.get_prompt_version(family_id_or_slug, version_number_or_id)

        rendered_msgs = render_messages(
            messages=version.messages_template,
            variable_definitions=version.variable_definitions,
            provided_values=variables,
        )
        tokens = estimate_tokens(rendered_msgs)

        return RenderResponse(
            rendered_messages=rendered_msgs,
            estimated_tokens=tokens,
            prompt_fingerprint=version.prompt_fingerprint,
        )

    async def validate_variables(
        self,
        family_id_or_slug: str,
        version_number_or_id: str,
        variables: dict[str, Any],
    ) -> VariableValidationResponse:
        """Validate variables against schema without rendering."""
        version = await self.get_prompt_version(family_id_or_slug, version_number_or_id)
        errors: list[str] = []

        try:
            validate_and_resolve_variables(version.variable_definitions, variables)
        except Exception as e:
            errors.append(str(e))

        return VariableValidationResponse(
            is_valid=len(errors) == 0,
            errors=errors,
        )
