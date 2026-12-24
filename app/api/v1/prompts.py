"""Prompt Family and Prompt Version REST API endpoints."""

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_prompt_service
from app.schemas.prompt import (
    PromptFamilyCreate,
    PromptFamilyResponse,
    PromptFamilyUpdate,
    PromptVersionCreate,
    PromptVersionResponse,
    PromptVersionUpdate,
    RenderRequest,
    RenderResponse,
    VariableValidationRequest,
    VariableValidationResponse,
)
from app.services.prompt_service import PromptService

router = APIRouter(tags=["Prompts"])


# -------------------------------------------------------------------------
# Prompt Families
# -------------------------------------------------------------------------


@router.post(
    "",
    response_model=PromptFamilyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a prompt family",
)
async def create_prompt_family(
    payload: PromptFamilyCreate,
    service: PromptService = Depends(get_prompt_service),
) -> PromptFamilyResponse:
    """Create a new prompt family entity."""
    family = await service.create_prompt_family(payload)
    return PromptFamilyResponse.model_validate(family)


@router.get(
    "",
    response_model=list[PromptFamilyResponse],
    summary="List prompt families",
)
async def list_prompt_families(
    tag: str | None = Query(None, description="Filter by tag"),
    search: str | None = Query(None, description="Search name, slug, or description"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    service: PromptService = Depends(get_prompt_service),
) -> list[PromptFamilyResponse]:
    """List all prompt families matching query criteria."""
    families = await service.list_prompt_families(
        tag=tag, search=search, limit=limit, offset=offset
    )
    return [PromptFamilyResponse.model_validate(f) for f in families]


@router.get(
    "/{family_id}",
    response_model=PromptFamilyResponse,
    summary="Get prompt family details",
)
async def get_prompt_family(
    family_id: str,
    service: PromptService = Depends(get_prompt_service),
) -> PromptFamilyResponse:
    """Get a prompt family by ID or slug."""
    family = await service.get_prompt_family(family_id)
    return PromptFamilyResponse.model_validate(family)


@router.patch(
    "/{family_id}",
    response_model=PromptFamilyResponse,
    summary="Update prompt family metadata",
)
async def update_prompt_family(
    family_id: str,
    payload: PromptFamilyUpdate,
    service: PromptService = Depends(get_prompt_service),
) -> PromptFamilyResponse:
    """Update name, description, or tags on an existing prompt family."""
    family = await service.update_prompt_family(family_id, payload)
    return PromptFamilyResponse.model_validate(family)


@router.delete(
    "/{family_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a prompt family",
)
async def delete_prompt_family(
    family_id: str,
    service: PromptService = Depends(get_prompt_service),
) -> None:
    """Delete a prompt family. Only allowed if it has no published versions."""
    await service.delete_prompt_family(family_id)


# -------------------------------------------------------------------------
# Prompt Versions
# -------------------------------------------------------------------------


def _format_version_response(v) -> PromptVersionResponse:
    return PromptVersionResponse(
        id=v.id,
        prompt_family_id=v.prompt_family_id,
        version_number=v.version_number,
        status=v.status,
        prompt_fingerprint=v.prompt_fingerprint,
        messages=v.messages_template,
        variable_definitions=v.variable_definitions,
        change_summary=v.change_summary,
        created_at=v.created_at,
        published_at=v.published_at,
    )


@router.post(
    "/{family_id}/versions",
    response_model=PromptVersionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a draft prompt version",
)
async def create_prompt_version(
    family_id: str,
    payload: PromptVersionCreate,
    service: PromptService = Depends(get_prompt_service),
) -> PromptVersionResponse:
    """Create a new DRAFT prompt version under the specified family."""
    version = await service.create_prompt_version(family_id, payload)
    return _format_version_response(version)


@router.get(
    "/{family_id}/versions",
    response_model=list[PromptVersionResponse],
    summary="List versions for a prompt family",
)
async def list_prompt_versions(
    family_id: str,
    status_filter: str | None = Query(
        None, alias="status", description="Filter by status (DRAFT, PUBLISHED, DEPRECATED)"
    ),
    service: PromptService = Depends(get_prompt_service),
) -> list[PromptVersionResponse]:
    """List all versions for a prompt family."""
    versions = await service.list_prompt_versions(family_id, status=status_filter)
    return [_format_version_response(v) for v in versions]


@router.get(
    "/{family_id}/versions/{version}",
    response_model=PromptVersionResponse,
    summary="Get prompt version details",
)
async def get_prompt_version(
    family_id: str,
    version: str,
    service: PromptService = Depends(get_prompt_service),
) -> PromptVersionResponse:
    """Get a prompt version by version number or ID."""
    v = await service.get_prompt_version(family_id, version)
    return _format_version_response(v)


@router.patch(
    "/{family_id}/versions/{version}",
    response_model=PromptVersionResponse,
    summary="Update a draft prompt version",
)
async def update_prompt_version(
    family_id: str,
    version: str,
    payload: PromptVersionUpdate,
    service: PromptService = Depends(get_prompt_service),
) -> PromptVersionResponse:
    """Update a prompt version. Rejects if the version is PUBLISHED or DEPRECATED."""
    v = await service.update_prompt_version(family_id, version, payload)
    return _format_version_response(v)


@router.delete(
    "/{family_id}/versions/{version}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a draft prompt version",
)
async def delete_prompt_version(
    family_id: str,
    version: str,
    service: PromptService = Depends(get_prompt_service),
) -> None:
    """Delete a prompt version. Rejects if the version is PUBLISHED or DEPRECATED."""
    await service.delete_prompt_version(family_id, version)


@router.post(
    "/{family_id}/versions/{version}/publish",
    response_model=PromptVersionResponse,
    summary="Publish a prompt version",
)
async def publish_prompt_version(
    family_id: str,
    version: str,
    service: PromptService = Depends(get_prompt_service),
) -> PromptVersionResponse:
    """Publish a draft prompt version, permanently freezing its content and schema."""
    v = await service.publish_prompt_version(family_id, version)
    return _format_version_response(v)


@router.post(
    "/{family_id}/versions/{version}/deprecate",
    response_model=PromptVersionResponse,
    summary="Deprecate a published prompt version",
)
async def deprecate_prompt_version(
    family_id: str,
    version: str,
    service: PromptService = Depends(get_prompt_service),
) -> PromptVersionResponse:
    """Mark a published prompt version as DEPRECATED."""
    v = await service.deprecate_prompt_version(family_id, version)
    return _format_version_response(v)


@router.post(
    "/{family_id}/versions/{version}/render",
    response_model=RenderResponse,
    summary="Dry-run render a prompt version",
)
async def render_prompt_version(
    family_id: str,
    version: str,
    payload: RenderRequest,
    service: PromptService = Depends(get_prompt_service),
) -> RenderResponse:
    """Substitute template variables and return rendered messages with token estimation."""
    return await service.render_prompt_version(family_id, version, payload.variables)


@router.post(
    "/{family_id}/versions/{version}/validate-variables",
    response_model=VariableValidationResponse,
    summary="Validate variables against a prompt schema",
)
async def validate_prompt_variables(
    family_id: str,
    version: str,
    payload: VariableValidationRequest,
    service: PromptService = Depends(get_prompt_service),
) -> VariableValidationResponse:
    """Validate supplied variables against prompt schema without rendering."""
    return await service.validate_variables(family_id, version, payload.variables)
