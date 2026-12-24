"""FastAPI main application entrypoint for evalforge-prompt-testing."""

import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import api_router
from app.api.v1.health import router as root_health_router
from app.core.config import settings
from app.core.exceptions import (
    BudgetExceededError,
    DatasetImportError,
    DuplicateSuiteMembershipError,
    EmptySuiteSnapshotError,
    ExecutionCaseResultNotFoundError,
    ExecutionImmutabilityViolationError,
    ExecutionRunNotFoundError,
    ExecutionVerificationError,
    IdempotencyPayloadConflictError,
    InvalidStateTransitionError,
    PromptCompatibilityError,
    PromptFamilyNotFoundError,
    PromptImmutabilityViolationError,
    PromptNotExecutableError,
    PromptSlugAlreadyExistsError,
    PromptTestingError,
    PromptVersionAlreadyExistsError,
    PromptVersionNotFoundError,
    SecretDetectedError,
    SnapshotNotExecutableError,
    SuiteImmutabilityViolationError,
    SuiteSnapshotNotFoundError,
    TemplateRenderError,
    TestCaseNotFoundError,
    TestCaseValidationError,
    TestSuiteNotFoundError,
)
from app.core.logging import logger, setup_logging
from app.db.session import init_db
from app.schemas.common import ProblemDetails
from app.services.task_manager import default_task_manager


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan setup and teardown."""
    setup_logging()
    logger.info("Initializing evalforge-prompt-testing database schema...")
    await init_db()
    logger.info(f"evalforge-prompt-testing started successfully on port {settings.PORT}.")
    yield
    logger.info("evalforge-prompt-testing shutting down.")
    await default_task_manager.shutdown()


app = FastAPI(
    title="EvalForge Project 04 — Prompt Testing Framework",
    version=settings.APP_VERSION,
    description="Independent evaluation and regression testing framework for versioned LLM prompts.",
    lifespan=lifespan,
)

# CORS Middleware for local frontend dashboard integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Correlation ID Middleware
@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next):
    corr_id = request.headers.get("X-Correlation-ID") or f"corr_{uuid.uuid4().hex}"
    request.state.correlation_id = corr_id
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = corr_id
    return response


# -------------------------------------------------------------------------
# Global Exception Handlers (RFC 7807)
# -------------------------------------------------------------------------


def _get_corr_id(request: Request) -> str:
    return getattr(request.state, "correlation_id", f"corr_{uuid.uuid4().hex}")


@app.exception_handler(PromptFamilyNotFoundError)
async def prompt_family_not_found_handler(request: Request, exc: PromptFamilyNotFoundError):
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=ProblemDetails(
            error_code="PROMPT_FAMILY_NOT_FOUND",
            message=exc.message,
            details=exc.details,
            remediation="Verify the prompt family ID or slug and retry.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(PromptVersionNotFoundError)
async def prompt_version_not_found_handler(request: Request, exc: PromptVersionNotFoundError):
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=ProblemDetails(
            error_code="PROMPT_VERSION_NOT_FOUND",
            message=exc.message,
            details=exc.details,
            remediation="Verify the prompt version number or ID and retry.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(PromptSlugAlreadyExistsError)
async def slug_already_exists_handler(request: Request, exc: PromptSlugAlreadyExistsError):
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=ProblemDetails(
            error_code="PROMPT_SLUG_ALREADY_EXISTS",
            message=exc.message,
            details=exc.details,
            remediation="Choose a unique slug for the prompt family.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(PromptVersionAlreadyExistsError)
async def version_already_exists_handler(request: Request, exc: PromptVersionAlreadyExistsError):
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=ProblemDetails(
            error_code="PROMPT_VERSION_ALREADY_EXISTS",
            message=exc.message,
            details=exc.details,
            remediation="Increment the version number (e.g. 1.0.1 or 2.0.0) and retry.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(PromptImmutabilityViolationError)
async def immutability_violation_handler(request: Request, exc: PromptImmutabilityViolationError):
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=ProblemDetails(
            error_code="PROMPT_IMMUTABILITY_VIOLATION",
            message=exc.message,
            details=exc.details,
            remediation="Published and deprecated prompt versions are permanently immutable. Create a new draft version instead.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(TemplateRenderError)
async def template_render_error_handler(request: Request, exc: TemplateRenderError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=ProblemDetails(
            error_code="TEMPLATE_RENDER_ERROR",
            message=exc.message,
            details=exc.details,
            remediation="Ensure all template placeholders are declared in variable_definitions and supplied values match declared types.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=ProblemDetails(
            error_code="SCHEMA_VALIDATION_ERROR",
            message="Request body or query parameters failed schema validation.",
            details={"validation_errors": exc.errors()},
            remediation="Check the request format against the OpenAPI schema.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(TestCaseNotFoundError)
async def test_case_not_found_handler(request: Request, exc: TestCaseNotFoundError):
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=ProblemDetails(
            error_code="TEST_CASE_NOT_FOUND",
            message=exc.message,
            details=exc.details,
            remediation="Verify the test case identifier and retry.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(TestSuiteNotFoundError)
async def test_suite_not_found_handler(request: Request, exc: TestSuiteNotFoundError):
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=ProblemDetails(
            error_code="TEST_SUITE_NOT_FOUND",
            message=exc.message,
            details=exc.details,
            remediation="Verify the test suite identifier and retry.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(SuiteSnapshotNotFoundError)
async def suite_snapshot_not_found_handler(request: Request, exc: SuiteSnapshotNotFoundError):
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=ProblemDetails(
            error_code="SUITE_SNAPSHOT_NOT_FOUND",
            message=exc.message,
            details=exc.details,
            remediation="Verify the suite snapshot identifier and retry.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(DuplicateSuiteMembershipError)
async def duplicate_suite_membership_handler(request: Request, exc: DuplicateSuiteMembershipError):
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=ProblemDetails(
            error_code="DUPLICATE_SUITE_MEMBERSHIP",
            message=exc.message,
            details=exc.details,
            remediation="Test case is already a member of this suite.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(SuiteImmutabilityViolationError)
async def suite_immutability_violation_handler(
    request: Request, exc: SuiteImmutabilityViolationError
):
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=ProblemDetails(
            error_code="SUITE_IMMUTABILITY_VIOLATION",
            message=exc.message,
            details=exc.details,
            remediation="Published suite snapshots are permanently immutable.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(EmptySuiteSnapshotError)
async def empty_suite_snapshot_handler(request: Request, exc: EmptySuiteSnapshotError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=ProblemDetails(
            error_code="EMPTY_SUITE_SNAPSHOT",
            message=exc.message,
            details=exc.details,
            remediation="Add at least one test case to the suite before creating a snapshot.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(TestCaseValidationError)
async def test_case_validation_handler(request: Request, exc: TestCaseValidationError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=ProblemDetails(
            error_code="TEST_CASE_VALIDATION_ERROR",
            message=exc.message,
            details=exc.details,
            remediation="Correct the invalid test case parameters.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(SecretDetectedError)
async def secret_detected_handler(request: Request, exc: SecretDetectedError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=ProblemDetails(
            error_code="SECRET_DETECTED_IN_INPUT",
            message=exc.message,
            details=exc.details,
            remediation="Remove API keys, passwords, and other credentials from test case inputs.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(PromptCompatibilityError)
async def prompt_compatibility_handler(request: Request, exc: PromptCompatibilityError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=ProblemDetails(
            error_code="PROMPT_COMPATIBILITY_ERROR",
            message=exc.message,
            details=exc.details,
            remediation="Ensure input variables match the associated prompt version contract.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(DatasetImportError)
async def dataset_import_handler(request: Request, exc: DatasetImportError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=ProblemDetails(
            error_code="DATASET_IMPORT_ERROR",
            message=exc.message,
            details=exc.details,
            remediation="Verify dataset package format and case definitions.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(ExecutionRunNotFoundError)
async def execution_run_not_found_handler(request: Request, exc: ExecutionRunNotFoundError):
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=ProblemDetails(
            error_code="EXECUTION_RUN_NOT_FOUND",
            message=exc.message,
            details=exc.details,
            remediation="Verify the execution run ID and retry.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(ExecutionCaseResultNotFoundError)
async def execution_case_result_not_found_handler(
    request: Request, exc: ExecutionCaseResultNotFoundError
):
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=ProblemDetails(
            error_code="EXECUTION_CASE_RESULT_NOT_FOUND",
            message=exc.message,
            details=exc.details,
            remediation="Verify the case result ID and retry.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(InvalidStateTransitionError)
async def invalid_state_transition_handler(request: Request, exc: InvalidStateTransitionError):
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=ProblemDetails(
            error_code="INVALID_STATE_TRANSITION",
            message=exc.message,
            details=exc.details,
            remediation="Check valid state transitions from the current execution status.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(ExecutionImmutabilityViolationError)
async def execution_immutability_violation_handler(
    request: Request, exc: ExecutionImmutabilityViolationError
):
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=ProblemDetails(
            error_code="EXECUTION_IMMUTABILITY_VIOLATION",
            message=exc.message,
            details=exc.details,
            remediation="Terminal execution runs are permanently immutable and cannot be updated.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(PromptNotExecutableError)
async def prompt_not_executable_handler(request: Request, exc: PromptNotExecutableError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=ProblemDetails(
            error_code="PROMPT_NOT_EXECUTABLE",
            message=exc.message,
            details=exc.details,
            remediation="Publish the prompt version before attempting execution.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(SnapshotNotExecutableError)
async def snapshot_not_executable_handler(request: Request, exc: SnapshotNotExecutableError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=ProblemDetails(
            error_code="SNAPSHOT_NOT_EXECUTABLE",
            message=exc.message,
            details=exc.details,
            remediation="Ensure the suite snapshot contains at least one test case.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(BudgetExceededError)
async def budget_exceeded_handler(request: Request, exc: BudgetExceededError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=ProblemDetails(
            error_code="BUDGET_EXCEEDED",
            message=exc.message,
            details=exc.details,
            remediation="Increase the execution budget cap or adjust test suite size.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(ExecutionVerificationError)
async def execution_verification_handler(request: Request, exc: ExecutionVerificationError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=ProblemDetails(
            error_code="EXECUTION_VERIFICATION_ERROR",
            message=exc.message,
            details=exc.details,
            remediation="Verify prompt and snapshot cryptographic integrity and configuration.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(IdempotencyPayloadConflictError)
async def idempotency_payload_conflict_handler(
    request: Request, exc: IdempotencyPayloadConflictError
):
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=ProblemDetails(
            error_code="IDEMPOTENCY_PAYLOAD_CONFLICT",
            message=exc.message,
            details=exc.details,
            remediation="Ensure requests using the same idempotency key provide identical configuration parameters.",
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


@app.exception_handler(PromptTestingError)
async def generic_prompt_testing_error_handler(request: Request, exc: PromptTestingError):
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content=ProblemDetails(
            error_code="PROMPT_TESTING_ERROR",
            message=exc.message,
            details=exc.details,
            correlation_id=_get_corr_id(request),
        ).model_dump(),
    )


# Include health endpoints at root level
app.include_router(root_health_router, prefix="")

# Include API v1 router
app.include_router(api_router, prefix="/api/v1")
