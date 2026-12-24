"""Database models for Test Cases, Test Suites, Membership, and Immutable Snapshots."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.exceptions import SuiteImmutabilityViolationError
from app.db.base import Base


def generate_prefixed_id(prefix: str) -> str:
    """Generate a prefixed identifier (e.g. tc_..., ts_..., snp_...)."""
    return f"{prefix}_{uuid.uuid4().hex}"


class TestCase(Base):
    """Evaluation test case with input variables, expected outcomes, and metadata."""

    __test__ = False

    __tablename__ = "test_cases"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: generate_prefixed_id("tc"),
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    input_variables: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    expected_outcomes: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    tags: Mapped[list] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    category: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    test_metadata: Mapped[dict] = mapped_column(
        "metadata",
        JSON,
        nullable=False,
        default=dict,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    # Relationships
    suite_memberships: Mapped[list["TestSuiteCase"]] = relationship(
        "TestSuiteCase",
        back_populates="test_case",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("idx_test_cases_name", "name"),
        Index("idx_test_cases_category", "category"),
    )


class TestSuite(Base):
    """Logical suite grouping multiple test cases with deterministic ordering."""

    __test__ = False

    __tablename__ = "test_suites"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: generate_prefixed_id("ts"),
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    tags: Mapped[list] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    prompt_family_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("prompt_families.id", ondelete="SET NULL"),
        nullable=True,
    )
    prompt_version_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("prompt_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    # Relationships
    case_memberships: Mapped[list["TestSuiteCase"]] = relationship(
        "TestSuiteCase",
        back_populates="suite",
        cascade="all, delete-orphan",
        order_by="TestSuiteCase.order_index",
    )
    snapshots: Mapped[list["SuiteSnapshot"]] = relationship(
        "SuiteSnapshot",
        back_populates="suite",
        cascade="all, delete-orphan",
        order_by="desc(SuiteSnapshot.created_at)",
    )

    __table_args__ = (
        Index("idx_test_suites_name", "name"),
        Index("idx_test_suites_prompt_family", "prompt_family_id"),
        Index("idx_test_suites_prompt_version", "prompt_version_id"),
    )


class TestSuiteCase(Base):
    """Ordered membership association between a TestSuite and a TestCase."""

    __test__ = False

    __tablename__ = "test_suite_cases"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: generate_prefixed_id("tsc"),
    )
    suite_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("test_suites.id", ondelete="CASCADE"),
        nullable=False,
    )
    case_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("test_cases.id", ondelete="CASCADE"),
        nullable=False,
    )
    order_index: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    suite: Mapped["TestSuite"] = relationship(
        "TestSuite",
        back_populates="case_memberships",
    )
    test_case: Mapped["TestCase"] = relationship(
        "TestCase",
        back_populates="suite_memberships",
    )

    __table_args__ = (
        UniqueConstraint("suite_id", "case_id", name="uq_suite_case"),
        Index("idx_suite_case_order", "suite_id", "order_index"),
    )


class SuiteSnapshot(Base):
    """Permanently immutable snapshot of an ordered test suite and its test cases."""

    __tablename__ = "suite_snapshots"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: generate_prefixed_id("snp"),
    )
    suite_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("test_suites.id", ondelete="RESTRICT"),
        nullable=False,
    )
    snapshot_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    snapshot_fingerprint: Mapped[str] = mapped_column(
        String(80),
        nullable=False,
    )
    snapshot_content: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
    )
    case_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    provenance_metadata: Mapped[dict] = mapped_column(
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
    suite: Mapped["TestSuite"] = relationship(
        "TestSuite",
        back_populates="snapshots",
    )

    __table_args__ = (
        UniqueConstraint("suite_id", "snapshot_version", name="uq_suite_snapshot_version"),
        Index("idx_snapshot_fingerprint", "snapshot_fingerprint"),
    )


# -----------------------------------------------------------------------------
# SQLAlchemy ORM Immutability Listeners for SuiteSnapshot
# -----------------------------------------------------------------------------


@event.listens_for(SuiteSnapshot, "before_update")
def receive_before_snapshot_update(mapper, connection, target: SuiteSnapshot) -> None:
    """Disallow any in-place updates to SuiteSnapshot entities via ORM session."""
    raise SuiteImmutabilityViolationError(
        f"Suite snapshot '{target.id}' (v{target.snapshot_version}) is permanently immutable and cannot be updated.",
        details={"snapshot_id": target.id, "suite_id": target.suite_id},
    )


@event.listens_for(SuiteSnapshot, "before_delete")
def receive_before_snapshot_delete(mapper, connection, target: SuiteSnapshot) -> None:
    """Disallow deletion of SuiteSnapshot entities via ORM session."""
    raise SuiteImmutabilityViolationError(
        f"Suite snapshot '{target.id}' (v{target.snapshot_version}) is permanently immutable and cannot be deleted.",
        details={"snapshot_id": target.id, "suite_id": target.suite_id},
    )
