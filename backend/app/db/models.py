"""SQLAlchemy models for `tasks` and `task_events`.

No relationship() anywhere: events are queried directly, which avoids async lazy loading.
CHECK constraints are built from the domain enums here; the migration hard-codes the same lists.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.domain.tasks import Kind, Module, ReasonCode, TaskStatus

from .types import UTCDateTime

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
    "uq": "uq_%(table_name)s_%(constraint_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _in_list(column: str, values: type) -> str:
    quoted = ", ".join(f"'{v.value}'" for v in values)
    return f"{column} IN ({quoted})"


PARAMS_TYPE = JSON().with_variant(JSONB(), "postgresql")


class TaskRow(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint(_in_list("module", Module), name="module"),
        CheckConstraint(_in_list("kind", Kind), name="kind"),
        CheckConstraint(_in_list("status", TaskStatus), name="status"),
        CheckConstraint("NOT (module = 'tickets' AND kind = 'book')", name="no_ticket_booking"),
        Index("ix_tasks_user_id_created_at", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64))
    module: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(16))
    params: Mapped[dict[str, Any]] = mapped_column(PARAMS_TYPE)
    status: Mapped[str] = mapped_column(String(32))
    version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)
    # Added in 0002. The candidate the user picked (awaiting_confirm onward), and what the user
    # is shown when the task ends: a handoff (next step + link) or a verified reservation.
    selected_candidate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    outcome: Mapped[dict[str, Any] | None] = mapped_column(PARAMS_TYPE, nullable=True)


class TaskEventRow(Base):
    __tablename__ = "task_events"
    __table_args__ = (
        CheckConstraint(
            f"from_status IS NULL OR {_in_list('from_status', TaskStatus)}", name="from_status"
        ),
        CheckConstraint(_in_list("to_status", TaskStatus), name="to_status"),
        CheckConstraint(_in_list("reason_code", ReasonCode), name="reason_code"),
    )

    # Primary key (task_id, version): orders a task's events and stops two events claiming the
    # same version. It also serves lookups by task_id, so there is no separate index.
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tasks.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32))
    reason_code: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


WATCH_STATUSES = ("active", "paused", "triggered")


class CandidateRow(Base):
    """One option found by a search, ranked. `data` holds what the adapter needs to act on it."""

    __tablename__ = "candidates"
    __table_args__ = (
        UniqueConstraint("task_id", "external_id", name="task_external_id"),
        Index("ix_candidates_task_id_rank", "task_id", "rank"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tasks.id"))
    user_id: Mapped[str] = mapped_column(String(64))
    external_id: Mapped[str] = mapped_column(String(128))
    label: Mapped[str] = mapped_column(String(200))
    starts_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    data: Mapped[dict[str, Any]] = mapped_column(PARAMS_TYPE)
    fit: Mapped[float] = mapped_column(Float)
    rank: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class ConfirmTokenRow(Base):
    """A single-use authorization for one commit: this user, this task, this candidate.

    Only the SHA-256 of the token is stored. `used_at` is set by the conditional UPDATE that
    consumes it, so two concurrent commits can't both succeed.
    """

    __tablename__ = "confirm_tokens"
    __table_args__ = (Index("ix_confirm_tokens_task_id", "task_id"),)

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64))
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tasks.id"))
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ReservationRow(Base):
    """A booking the backend verified against the adapter's result page."""

    __tablename__ = "reservations"
    __table_args__ = (UniqueConstraint("task_id", name="task_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tasks.id"))
    user_id: Mapped[str] = mapped_column(String(64))
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id"))
    module: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    confirmation_code: Mapped[str] = mapped_column(String(64))
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime)
    ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class WatchRow(Base):
    """A persistent seat watch. `open_seq` counts closed->open transitions seen so far."""

    __tablename__ = "watches"
    __table_args__ = (
        CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in WATCH_STATUSES) + ")", name="status"
        ),
        Index("ix_watches_user_id_created_at", "user_id", "created_at"),
        Index("ix_watches_status_next_check_at", "status", "next_check_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64))
    task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    module: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(200))
    # Course watch target: term + course (+ one package, or any package when null).
    term_code: Mapped[str] = mapped_column(String(8))
    subject_code: Mapped[str] = mapped_column(String(8))
    course_id: Mapped[str] = mapped_column(String(16))
    class_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16))
    last_open_seats: Mapped[int | None] = mapped_column(Integer, nullable=True)
    open_seq: Mapped[int] = mapped_column(Integer)
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    next_check_at: Mapped[datetime] = mapped_column(UTCDateTime)
    consecutive_errors: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)


class AlertRow(Base):
    """A seat-open alert. (watch_id, open_seq) is unique: one alert per opening, ever."""

    __tablename__ = "alerts"
    __table_args__ = (
        UniqueConstraint("watch_id", "open_seq", name="watch_open_seq"),
        Index("ix_alerts_user_id_created_at", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64))
    watch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("watches.id"))
    open_seq: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(String(500))
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    delivered_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class UserPreferencesRow(Base):
    __tablename__ = "user_preferences"
    __table_args__ = (
        CheckConstraint(
            "preferred_time IN ('any', 'morning', 'afternoon', 'evening')", name="preferred_time"
        ),
        CheckConstraint(
            "notification_channel IN ('browser', 'email', 'both')", name="notification_channel"
        ),
        CheckConstraint(
            "course_term IS NULL OR course_term IN ('1272', '1274')", name="course_term"
        ),
    )

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    preferred_time: Mapped[str] = mapped_column(String(16))
    notification_channel: Mapped[str] = mapped_column(String(16))
    avoid_fridays: Mapped[bool] = mapped_column(Boolean)
    # Added in 0003: the semester course searches default to (null = not chosen yet).
    course_term: Mapped[str | None] = mapped_column(String(4), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)


class ApiTokenRow(Base):
    """Bearer tokens for non-dev identities. Only the SHA-256 is stored."""

    __tablename__ = "api_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
