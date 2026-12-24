"""Pydantic schemas for Execution Runs, Case Results, Provider Attempts, Assertions, and Events."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ExecutionRunCreate(BaseModel):
    """Payload to create and verify a new ExecutionRun."""

    prompt_version_id: str = Field(
        ..., description="Target immutable prompt version ID (must be PUBLISHED)"
    )
    snapshot_id: str = Field(..., description="Target frozen test suite snapshot ID")
    provider: str = Field(
        ..., description="Provider identifier (e.g. 'mock', 'openai', 'anthropic')"
    )
    model: str = Field(
        default="", description="Model identifier (e.g. 'gpt-4o-mini', 'claude-3-5-sonnet')"
    )
    model_identifier: str | None = Field(
        default=None, description="Alternative alias for model identifier"
    )
    execution_config: dict[str, Any] = Field(
        default_factory=dict, description="Execution parameters (temperature, seed, etc.)"
    )
    assertion_config: dict[str, Any] = Field(
        default_factory=dict, description="Assertion configurations"
    )
    max_budget_usd: Decimal | None = Field(
        default=None, ge=0, description="Optional maximum financial budget cap in USD"
    )
    parent_execution_id: str | None = Field(
        default=None, description="Optional parent execution ID for lineage tracking"
    )
    idempotency_key: str | None = Field(
        default=None, description="Client-supplied idempotency key for deduplication"
    )
    auto_start: bool | None = Field(
        default=None,
        description="Whether to immediately schedule execution in background (defaults True for mock or configured providers)",
    )

    @model_validator(mode="before")
    @classmethod
    def resolve_model_identifier(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "model_identifier" in data and not data.get("model"):
                data["model"] = data["model_identifier"]
            elif "model" in data and not data.get("model_identifier"):
                data["model_identifier"] = data["model"]
        return data


# Alias for Phase 3.0 API Contract consistency
ExecutionCreateRequest = ExecutionRunCreate


class ExecutionRunTransitionRequest(BaseModel):
    """Payload to transition an execution run to a target lifecycle state."""

    target_status: str = Field(
        ...,
        description="Target status: RUNNING, COMPLETED, COMPLETED_WITH_FAILURES, FAILED, CANCELLED",
    )
    failure_code: str | None = Field(default=None, description="Optional failure category code")
    failure_summary: str | None = Field(
        default=None, description="Optional diagnostic failure message"
    )


class BudgetReservationRequest(BaseModel):
    """Payload to reserve financial budget atomically."""

    amount_usd: Decimal = Field(
        ..., gt=0, description="Amount in USD to reserve from remaining budget"
    )


class CostRecordRequest(BaseModel):
    """Payload to record actual cost and release budget reservation."""

    actual_cost_usd: Decimal = Field(..., ge=0, description="Actual financial cost incurred in USD")
    released_reservation_usd: Decimal = Field(
        ..., ge=0, description="Amount of reserved budget to release"
    )
    input_tokens: int = Field(default=0, ge=0, description="Input tokens consumed")
    output_tokens: int = Field(default=0, ge=0, description="Output tokens generated")


class ExecutionCaseResultCreate(BaseModel):
    """Payload to create an initial test case result record."""

    test_case_source_id: str = Field(..., description="Source test case ID from the snapshot")
    case_order: int = Field(..., ge=0, description="Frozen ordering index of the case")
    rendered_prompt: Any = Field(
        default_factory=list, description="Hydrated prompt payload (e.g. list of messages)"
    )
    status: str = Field(default="QUEUED", description="Initial case status")


class ExecutionCaseResultUpdate(BaseModel):
    """Payload to record the outcome of an executed case."""

    status: str = Field(..., description="Final case status: PASSED, FAILED, ERROR, CANCELLED")
    response_content: str | None = Field(default=None, description="Model completion text")
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    estimated_cost_usd: Decimal = Field(default=Decimal("0.000000"), ge=0)
    actual_cost_usd: Decimal = Field(default=Decimal("0.000000"), ge=0)
    failure_code: str | None = None
    failure_summary: str | None = None


class ProviderAttemptCreate(BaseModel):
    """Payload to record an individual provider network attempt."""

    attempt_number: int = Field(..., ge=1)
    provider: str
    model: str
    status: str = Field(
        ...,
        description="SUCCESS, TIMEOUT, RATE_LIMIT, AMBIGUOUS_TIMEOUT, BAD_REQUEST, AUTH_ERROR, SERVER_ERROR",
    )
    request_fingerprint: str | None = None
    provider_request_id: str | None = None
    error_category: str | None = None
    retryable: bool = False
    ambiguous_outcome: bool = False
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    estimated_cost_usd: Decimal = Field(default=Decimal("0.000000"), ge=0)
    actual_cost_usd: Decimal = Field(default=Decimal("0.000000"), ge=0)


class AssertionResultCreate(BaseModel):
    """Payload to record an evaluated assertion outcome."""

    assertion_type: str
    assertion_specification: dict[str, Any] = Field(default_factory=dict)
    status: str = Field(..., description="PASSED, FAILED, ERROR, SKIPPED")
    expected_value: Any | None = None
    actual_value: Any | None = None
    failure_message: str | None = None
    execution_duration_ms: int = Field(default=0, ge=0)


class ExecutionEventCreate(BaseModel):
    """Payload to record an append-only execution event."""

    event_type: str
    event_data: dict[str, Any] = Field(default_factory=dict)
    execution_case_result_id: str | None = None


# -----------------------------------------------------------------------------
# Response Schemas
# -----------------------------------------------------------------------------


class ProviderAttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    execution_case_result_id: str
    attempt_number: int
    provider: str
    model: str
    status: str
    error_category: str | None = None
    retryable: bool
    ambiguous_outcome: bool
    input_tokens: int
    output_tokens: int
    total_tokens: int = 0
    latency_ms: int
    estimated_cost_usd: Decimal
    actual_cost_usd: Decimal
    started_at: datetime
    completed_at: datetime | None = None


class AssertionResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    execution_case_result_id: str
    assertion_type: str
    assertion_specification: dict[str, Any]
    status: str
    expected_value: Any | None = None
    actual_value: Any | None = None
    failure_message: str | None = None
    execution_duration_ms: int
    created_at: datetime


class ExecutionCaseResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    execution_run_id: str
    test_case_source_id: str
    case_order: int
    rendered_prompt: Any
    status: str
    response_content: str | None = None
    input_tokens: int
    output_tokens: int
    total_tokens: int = 0
    latency_ms: int
    estimated_cost_usd: Decimal
    actual_cost_usd: Decimal
    failure_code: str | None = None
    failure_summary: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class ExecutionEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    execution_run_id: str
    execution_case_result_id: str | None = None
    event_type: str
    event_data: dict[str, Any]
    created_at: datetime


class ExecutionRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    parent_execution_id: str | None = None
    prompt_family_id: str
    prompt_version_id: str
    prompt_fingerprint: str
    prompt_fingerprint_version: str
    suite_id: str
    snapshot_id: str
    dataset_fingerprint: str
    dataset_fingerprint_version: str
    execution_fingerprint: str
    provider: str
    model: str
    execution_config: dict[str, Any]
    assertion_config: dict[str, Any]
    status: str
    max_budget_usd: Decimal | None = None
    reserved_budget_usd: Decimal
    actual_cost_usd: Decimal
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int = 0
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    cancellation_requested_at: datetime | None = None
    failure_code: str | None = None
    failure_summary: str | None = None
    idempotency_key: str | None = None


# Alias for Phase 3.0 API Contract consistency
ExecutionResponse = ExecutionRunResponse


# -----------------------------------------------------------------------------
# Analytical Summary & Lifecycle Response Schemas
# -----------------------------------------------------------------------------


class CaseMetrics(BaseModel):
    """Aggregate case execution metrics."""

    total_cases: int = Field(default=0, ge=0)
    passed: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    errored: int = Field(default=0, ge=0)
    cancelled: int = Field(default=0, ge=0)
    pass_rate_pct: float = Field(default=0.0, ge=0.0, le=100.0)


class TokenMetrics(BaseModel):
    """Aggregate token consumption and monetary expenditure."""

    total_input_tokens: int = Field(default=0, ge=0)
    total_output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    estimated_cost_usd: Decimal = Field(default=Decimal("0.000000"), ge=0)
    actual_cost_usd: Decimal = Field(default=Decimal("0.000000"), ge=0)


class LatencyMetrics(BaseModel):
    """Execution latency percentiles in milliseconds."""

    min_ms: int = Field(default=0, ge=0)
    p50_ms: int = Field(default=0, ge=0)
    p90_ms: int = Field(default=0, ge=0)
    p95_ms: int = Field(default=0, ge=0)
    p99_ms: int = Field(default=0, ge=0)
    max_ms: int = Field(default=0, ge=0)
    mean_ms: float = Field(default=0.0, ge=0)


class AssertionMetrics(BaseModel):
    """Aggregate assertion verification statistics."""

    total_assertions_evaluated: int = Field(default=0, ge=0)
    passed: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    errored: int = Field(default=0, ge=0)
    failure_breakdown_by_evaluator: dict[str, int] = Field(default_factory=dict)


class ProviderAttemptMetrics(BaseModel):
    """Audit metrics for provider invocations and retries."""

    total_attempts: int = Field(default=0, ge=0)
    initial_attempts: int = Field(default=0, ge=0)
    retried_attempts: int = Field(default=0, ge=0)
    rate_limits_encountered: int = Field(default=0, ge=0)
    ambiguous_timeouts_encountered: int = Field(default=0, ge=0)


class ExecutionSummaryResponse(BaseModel):
    """Comprehensive analytical summary for an execution run."""

    execution_id: str
    status: str
    duration_seconds: float = Field(default=0.0, ge=0)
    case_metrics: CaseMetrics
    token_metrics: TokenMetrics
    latency_metrics: LatencyMetrics
    assertion_metrics: AssertionMetrics
    provider_attempt_metrics: ProviderAttemptMetrics
    estimated_cost_usd: Decimal = Field(default=Decimal("0.000000"))
    actual_cost_usd: Decimal = Field(default=Decimal("0.000000"))
    reserved_budget_usd: Decimal = Field(default=Decimal("0.000000"))
    is_simulated_cost: bool = Field(
        default=False,
        description="True if provider is mock/synthetic; False for real monetary API expenditure.",
    )
    pricing_snapshot: dict[str, Any] | None = Field(
        default=None,
        description="Immutable pricing rates and catalog version captured for this run.",
    )


class ExecutionCancelResponse(BaseModel):
    """Response returned upon cooperative cancellation request."""

    id: str
    status: str
    message: str = Field(
        default="Execution cancellation initiated. In-flight requests will terminate gracefully."
    )
    cases_completed_before_cancellation: int | None = None
    cases_cancelled: int | None = None
