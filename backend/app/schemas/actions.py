"""JSON contract for task actions, watches, alerts and preferences (side panel <-> backend)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.schemas.tasks import TaskOut


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    label: str
    starts_at: datetime | None
    ends_at: datetime | None
    fit: float
    rank: int
    data: dict[str, Any]


class Handoff(BaseModel):
    reason: str
    message: str
    url: str | None = None
    phone: str | None = None


class AdapterRequest(BaseModel):
    """Tell the extension to run a site adapter. `path` is relative to the backend URL."""

    site: Literal["prairietest_fixture"]
    op: Literal["search", "book"]
    path: str


class WatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID | None
    module: str
    title: str
    term_code: str
    class_number: int | None
    status: Literal["active", "paused", "triggered"]
    last_open_seats: int | None
    open_seq: int
    last_checked_at: datetime | None
    created_at: datetime


class ReservationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    title: str
    location: str | None
    confirmation_code: str
    starts_at: datetime
    ends_at: datetime | None
    ics_path: str


class ActionResponse(BaseModel):
    task: TaskOut
    reply: str
    candidates: list[CandidateOut] = Field(default_factory=list)
    handoff: Handoff | None = None
    adapter: AdapterRequest | None = None
    watch: WatchOut | None = None
    reservation: ReservationOut | None = None


class VersionIn(_In):
    expected_version: int = Field(ge=1)


class AdapterCandidateIn(_In):
    external_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")
    label: str = Field(min_length=1, max_length=200)
    course: str = Field(min_length=1, max_length=32)
    exam: str | None = Field(None, max_length=64)
    starts_at: AwareDatetime
    ends_at: AwareDatetime | None = None
    location: str | None = Field(None, max_length=200)
    seats_left: int | None = Field(None, ge=0, le=10000)


class AdapterResultIn(_In):
    expected_version: int = Field(ge=1)
    page_state: Literal["expected_page", "login_required", "error", "unexpected"]
    candidates: list[AdapterCandidateIn] = Field(default_factory=list, max_length=100)


class SelectIn(_In):
    expected_version: int = Field(ge=1)
    candidate_id: UUID


class ConfirmIn(_In):
    expected_version: int = Field(ge=1)
    candidate_id: UUID
    # Sent only by the confirm dialog's Confirm button.
    confirmed: Literal[True]


class ConfirmOut(BaseModel):
    confirm_token: str
    expires_at: datetime
    candidate_id: UUID


class CommitIn(_In):
    candidate_id: UUID
    confirm_token: str = Field(min_length=10, max_length=200)


class ConfirmationIn(_In):
    confirmation_code: str = Field(min_length=4, max_length=64, pattern=r"^[A-Za-z0-9-]+$")
    course: str = Field(min_length=1, max_length=32)
    exam: str | None = Field(None, max_length=64)
    starts_at: AwareDatetime
    ends_at: AwareDatetime | None = None
    location: str | None = Field(None, max_length=200)


class BookingResultIn(_In):
    candidate_id: UUID
    outcome: Literal["confirmed", "not_confirmed", "error"]
    confirmation: ConfirmationIn | None = None
    # Trimmed, redacted page text for the Jev `success` check. Never stored.
    page_text: str = Field("", max_length=4000)


class WatchCreateIn(_In):
    candidate_id: UUID


class WatchPatchIn(_In):
    active: bool


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    watch_id: UUID
    title: str
    message: str
    url: str | None
    created_at: datetime
    delivered_at: datetime | None


class PreferencesIO(_In):
    preferred_time: Literal["any", "morning", "afternoon", "evening"] = "any"
    notification_channel: Literal["browser", "email", "both"] = "browser"
    avoid_fridays: bool = False


class StatusOut(BaseModel):
    user: str
    extraction: Literal["offline_rules", "anthropic"]
    decisions: Literal["offline_rules", "jev"]
    course_source: str
    fixtures: bool
    watcher: bool
