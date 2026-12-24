"""Database models for Prompt Families and Prompt Versions."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    inspect,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.exceptions import PromptImmutabilityViolationError
from app.db.base import Base


def generate_prefixed_id(prefix: str) -> str:
    """Generate a prefixed identifier (e.g. pmt_..., ver_...)."""
    return f"{prefix}_{uuid.uuid4().hex}"


class PromptFamily(Base):
    """Top-level prompt family representing a logical prompt task."""

    __tablename__ = "prompt_families"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: generate_prefixed_id("pmt"),
    )
    slug: Mapped[str] = mapped_column(
        String(128),
        unique=True,
        nullable=False,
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
    versions: Mapped[list["PromptVersion"]] = relationship(
        "PromptVersion",
        back_populates="family",
        cascade="all, delete-orphan",
        order_by="desc(PromptVersion.created_at)",
    )

    __table_args__ = (Index("idx_prompt_families_slug", "slug", unique=True),)


class PromptVersion(Base):
    """Immutable version of a prompt family with multi-role messages and variable definitions."""

    __tablename__ = "prompt_versions"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: generate_prefixed_id("ver"),
    )
    prompt_family_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("prompt_families.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_number: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="DRAFT",
    )  # DRAFT, PUBLISHED, DEPRECATED
    prompt_fingerprint: Mapped[str] = mapped_column(
        String(96),
        nullable=False,
    )
    messages_template: Mapped[list] = mapped_column(
        JSON,
        nullable=False,
    )  # list of {"role": str, "template": str}
    variable_definitions: Mapped[list] = mapped_column(
        JSON,
        nullable=False,
    )  # list of {"name": str, "type": str, "is_required": bool, ...}
    change_summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Relationships
    family: Mapped["PromptFamily"] = relationship(
        "PromptFamily",
        back_populates="versions",
    )

    __table_args__ = (
        UniqueConstraint("prompt_family_id", "version_number", name="uq_family_version"),
        Index("idx_prompt_versions_family", "prompt_family_id"),
        Index("idx_prompt_versions_fingerprint", "prompt_fingerprint"),
        Index("idx_prompt_versions_family_version", "prompt_family_id", "version_number"),
    )


@event.listens_for(PromptVersion, "before_update")
def check_prompt_version_immutability_on_update(mapper, connection, target: PromptVersion) -> None:
    """Enforce immutability rules on PromptVersion updates at the ORM layer."""
    state = inspect(target)
    status_history = state.get_history("status", True)

    old_status = None
    if status_history.deleted:
        old_status = status_history.deleted[0]
    elif status_history.unchanged:
        old_status = status_history.unchanged[0]

    if old_status in ("PUBLISHED", "DEPRECATED"):
        if old_status == "DEPRECATED":
            raise PromptImmutabilityViolationError(
                f"Cannot update prompt version '{target.id}': version is DEPRECATED and permanently immutable."
            )

        if target.status != "DEPRECATED":
            raise PromptImmutabilityViolationError(
                f"Cannot update prompt version '{target.id}': version is PUBLISHED and immutable."
            )

        protected_attrs = [
            "messages_template",
            "variable_definitions",
            "prompt_fingerprint",
            "version_number",
            "prompt_family_id",
            "change_summary",
        ]
        modified = [
            attr
            for attr in protected_attrs
            if state.attrs.get(attr) and state.attrs.get(attr).history.has_changes()
        ]
        if modified:
            raise PromptImmutabilityViolationError(
                f"Cannot modify content of PUBLISHED prompt version '{target.id}'. Attributes: {modified}."
            )


@event.listens_for(PromptVersion, "before_delete")
def check_prompt_version_immutability_on_delete(mapper, connection, target: PromptVersion) -> None:
    """Enforce immutability rules on PromptVersion deletion at the ORM layer."""
    if target.status in ("PUBLISHED", "DEPRECATED"):
        raise PromptImmutabilityViolationError(
            f"Cannot delete prompt version '{target.id}': version is {target.status} and permanently immutable."
        )
