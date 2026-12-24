"""API dependency injection utilities."""

import secrets

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.db.session import get_db
from app.services.assertion_service import AssertionService
from app.services.dataset_service import DatasetService
from app.services.execution_runner_service import ExecutionRunnerService
from app.services.execution_service import ExecutionService
from app.services.prompt_service import PromptService
from app.services.provider_service import ProviderService
from app.services.task_manager import ExecutionTaskManager, default_task_manager


def get_prompt_service(session: AsyncSession = Depends(get_db)) -> PromptService:
    """FastAPI dependency injecting PromptService with the current DB session."""
    return PromptService(session=session)


def get_dataset_service(session: AsyncSession = Depends(get_db)) -> DatasetService:
    """FastAPI dependency injecting DatasetService with the current DB session."""
    return DatasetService(session=session)


def get_execution_service(session: AsyncSession = Depends(get_db)) -> ExecutionService:
    """FastAPI dependency injecting ExecutionService with the current DB session."""
    return ExecutionService(session=session)


def get_provider_service(session: AsyncSession = Depends(get_db)) -> ProviderService:
    """FastAPI dependency injecting ProviderService with the current DB session."""
    return ProviderService(session=session)


def get_assertion_service(session: AsyncSession = Depends(get_db)) -> AssertionService:
    """FastAPI dependency injecting AssertionService with the current DB session."""
    return AssertionService(session=session)


def get_execution_runner_service(
    session: AsyncSession = Depends(get_db),
) -> ExecutionRunnerService:
    """FastAPI dependency injecting ExecutionRunnerService with the current DB session."""
    return ExecutionRunnerService(session=session)


def get_task_manager() -> ExecutionTaskManager:
    """FastAPI dependency injecting the default ExecutionTaskManager."""
    return default_task_manager


def get_session_factory(
    session: AsyncSession = Depends(get_db),
) -> async_sessionmaker[AsyncSession]:
    """FastAPI dependency injecting an async sessionmaker bound to the active engine."""
    return async_sessionmaker(
        bind=session.bind,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


async def verify_service_token(
    request: Request,
    x_evalforge_service_token: str | None = Header(default=None, alias="X-EvalForge-Service-Token"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> str:
    """Validate inter-service authentication credential at HTTP boundary.

    Accepts token via either 'X-EvalForge-Service-Token' header or
    'Authorization: Bearer <token>' header.

    Enforces constant-time comparison. Fails closed if server configuration
    is missing or empty.
    """
    expected_token = getattr(settings, "SERVICE_TOKEN", None)

    if not expected_token or not expected_token.strip():
        # Fail closed: misconfigured server credential
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Service authentication misconfigured: service token is not set",
        )

    provided_token: str | None = None
    if x_evalforge_service_token is not None:
        token_candidate = x_evalforge_service_token.strip()
        if token_candidate:
            provided_token = token_candidate

    bearer_token: str | None = None
    if authorization is not None:
        parts = authorization.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            bearer_candidate = parts[1].strip()
            if bearer_candidate:
                bearer_token = bearer_candidate
        elif provided_token is None:
            # Malformed Authorization header
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication failed: malformed Authorization header, expected 'Bearer <token>'",
                headers={"WWW-Authenticate": "Bearer"},
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication failed: conflicting or malformed Authorization header",
                headers={"WWW-Authenticate": "Bearer"},
            )

    if provided_token is not None and bearer_token is not None:
        if not secrets.compare_digest(provided_token, bearer_token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication failed: conflicting authentication headers",
                headers={"WWW-Authenticate": "Bearer"},
            )
    elif provided_token is None:
        provided_token = bearer_token

    if not provided_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required: missing service authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Constant-time comparison
    if not secrets.compare_digest(provided_token, expected_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed: invalid service authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return provided_token
