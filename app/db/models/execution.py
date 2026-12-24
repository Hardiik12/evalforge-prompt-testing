"""Database models for Execution Runs, Case Results, Provider Attempts, Assertions, and Events."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.exceptions import ExecutionImmutabilityViolationError
from app.db.base import Base


def generate_prefixed_id(prefix: str) -> str:
    """Generate a prefixed identifier (e.g. run_..., ecr_..., att_..., asr_..., evt_...)."""
    return f"{prefix}_{uuid.uuid4().hex}"


TERMINAL_EXECUTION_STATUSES = {
    "COMPLETED",
    "COMPLETED_WITH_FAILURES",
    "FAILED",
    "CANCELLED",
}


class ExecutionRun(Base):
    """Represents a frozen, verifiable execution run of a test suite snapshot against an immutable prompt version."""

    __tablename__ = "execution_runs"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: generate_prefixed_id("run"),
    )
    parent_execution_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("execution_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Prompt references
    prompt_family_id: Mapped[str] = mapped_column(
        String(36),
        nullable=False,
        index=True,
    )
    prompt_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("prompt_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    prompt_fingerprint: Mapped[str] = mapped_column(
        String(80),
        nullable=False,
    )
    prompt_fingerprint_version: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="PROMPT_V2",
    )

    # Dataset references
    suite_id: Mapped[str] = mapped_column(
        String(36),
        nullable=False,
        index=True,
    )
    snapshot_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("suite_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dataset_fingerprint: Mapped[str] = mapped_column(
        String(80),
        nullable=False,
    )
    dataset_fingerprint_version: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="DATASET_V2",
    )

    # Composite execution fingerprint
    execution_fingerprint: Mapped[str] = mapped_column(
        String(80),
        nullable=False,
        index=True,
    )

    # Provider & Model configuration
    provider: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )
    model: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    execution_config: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    assertion_config: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )

    # Lifecycle state
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="QUEUED",
        index=True,
    )

    # Exact monetary accounting (Numeric 10, 6)
    max_budget_usd: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 6),
        nullable=True,
    )
    reserved_budget_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 6),
        nullable=False,
        default=Decimal("0.000000"),
    )
    actual_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 6),
        nullable=False,
        default=Decimal("0.000000"),
    )

    # Token accounting
    total_input_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    total_output_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    @property
    def total_tokens(self) -> int:
        return (self.total_input_tokens or 0) + (self.total_output_tokens or 0)

    # Atomic Idempotency Claiming (Unique, Nullable)
    idempotency_key: Mapped[str | None] = mapped_column(
        String(128),
        unique=True,
        nullable=True,
        index=True,
    )

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    cancellation_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Diagnostics
    failure_code: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
    failure_summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # Relationships
    prompt_version = relationship("PromptVersion")
    snapshot = relationship("SuiteSnapshot")
    case_results: Mapped[list["ExecutionCaseResult"]] = relationship(
        "ExecutionCaseResult",
        back_populates="execution_run",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    events: Mapped[list["ExecutionEvent"]] = relationship(
        "ExecutionEvent",
        back_populates="execution_run",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    parent_execution: Mapped["ExecutionRun | None"] = relationship(
        "ExecutionRun",
        remote_side=[id],
    )

    __table_args__ = (
        Index("idx_execution_runs_status", "status"),
        Index("idx_execution_runs_created_at", "created_at"),
    )


class ExecutionCaseResult(Base):
    """Frozen result for an individual test case within an execution run."""

    __tablename__ = "execution_case_results"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: generate_prefixed_id("ecr"),
    )
    execution_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("execution_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    test_case_source_id: Mapped[str] = mapped_column(
        String(36),
        nullable=False,
        index=True,
    )
    case_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    rendered_prompt: Mapped[Any] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="QUEUED",
        index=True,
    )
    response_content: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    input_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    output_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    @property
    def total_tokens(self) -> int:
        return (self.input_tokens or 0) + (self.output_tokens or 0)

    latency_ms: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 6),
        nullable=False,
        default=Decimal("0.000000"),
    )
    actual_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 6),
        nullable=False,
        default=Decimal("0.000000"),
    )
    failure_code: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
    failure_summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Relationships
    execution_run: Mapped["ExecutionRun"] = relationship(
        "ExecutionRun",
        back_populates="case_results",
    )
    attempts: Mapped[list["ProviderAttempt"]] = relationship(
        "ProviderAttempt",
        back_populates="case_result",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    assertions: Mapped[list["AssertionResult"]] = relationship(
        "AssertionResult",
        back_populates="case_result",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("execution_run_id", "test_case_source_id", name="uq_run_case_source"),
        Index("idx_ecr_run_order", "execution_run_id", "case_order"),
    )


class ProviderAttempt(Base):
    """Independent audit record of an individual network/API attempt to an LLM provider."""

    __tablename__ = "provider_attempts"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: generate_prefixed_id("att"),
    )
    execution_case_result_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("execution_case_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )
    model: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    request_fingerprint: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )
    provider_request_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )
    error_category: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
    retryable: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )
    ambiguous_outcome: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )
    input_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    output_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    @property
    def total_tokens(self) -> int:
        return (self.input_tokens or 0) + (self.output_tokens or 0)

    latency_ms: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 6),
        nullable=False,
        default=Decimal("0.000000"),
    )
    actual_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 6),
        nullable=False,
        default=Decimal("0.000000"),
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Relationships
    case_result: Mapped["ExecutionCaseResult"] = relationship(
        "ExecutionCaseResult",
        back_populates="attempts",
    )

    __table_args__ = (
        UniqueConstraint("execution_case_result_id", "attempt_number", name="uq_case_attempt_num"),
    )


class AssertionResult(Base):
    """Result of an individual assertion evaluator executed on a test case completion."""

    __tablename__ = "assertion_results"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: generate_prefixed_id("asr"),
    )
    execution_case_result_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("execution_case_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    assertion_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )
    assertion_specification: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        index=True,
    )
    expected_value: Mapped[Any] = mapped_column(
        JSON,
        nullable=True,
    )
    actual_value: Mapped[Any] = mapped_column(
        JSON,
        nullable=True,
    )
    failure_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    execution_duration_ms: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    case_result: Mapped["ExecutionCaseResult"] = relationship(
        "ExecutionCaseResult",
        back_populates="assertions",
    )


class ExecutionEvent(Base):
    """Append-only audit record for execution lifecycle transitions and system events."""

    __tablename__ = "execution_events"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: generate_prefixed_id("evt"),
    )
    execution_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("execution_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    execution_case_result_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("execution_case_results.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )
    event_data: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    execution_run: Mapped["ExecutionRun"] = relationship(
        "ExecutionRun",
        back_populates="events",
    )


# -----------------------------------------------------------------------------
# SQLAlchemy ORM Immutability Listeners for ExecutionRun
# -----------------------------------------------------------------------------


@event.listens_for(ExecutionRun, "before_update")
def receive_before_execution_run_update(mapper, connection, target: ExecutionRun) -> None:
    """Disallow modifications to terminal execution runs via ORM session."""
    from sqlalchemy.orm import attributes

    hist = attributes.get_history(target, "status")
    if hist.has_changes():
        old_status = hist.deleted[0] if hist.deleted else target.status
        if old_status in TERMINAL_EXECUTION_STATUSES:
            raise ExecutionImmutabilityViolationError(
                f"ExecutionRun '{target.id}' is in terminal state '{old_status}' and cannot be modified.",
                details={"execution_id": target.id, "current_status": old_status},
            )
    else:
        if target.status in TERMINAL_EXECUTION_STATUSES:
            raise ExecutionImmutabilityViolationError(
                f"ExecutionRun '{target.id}' is in terminal state '{target.status}' and cannot be modified.",
                details={"execution_id": target.id, "current_status": target.status},
            )
