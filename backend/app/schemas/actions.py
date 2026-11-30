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


class CourseLookupRequest(BaseModel):
    """Tell the extension to look up `query` in term `term_code` on UW's public course search,
    in the user's browser, and post the result to /tasks/{id}/course-result. `designation` is
    set when the user named a course number ("COMP SCI 354"); the hit must match it exactly.
    """

    site: Literal["enroll_live"]
    op: Literal["search"]
    query: str
    designation: str | None
    term_code: str
    term_name: str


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
    adapter: AdapterRequest | CourseLookupRequest | None = None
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


# --- live course results (the extension trims UW's packages to exactly these fields) ---------


class _Live(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class LiveMeetingIn(_Live):
    meeting_type: str | None = Field(None, alias="meetingType", max_length=32)
    start: int | None = Field(None, alias="meetingTimeStart")
    end: int | None = Field(None, alias="meetingTimeEnd")
    days: list[str] = Field(default_factory=list, alias="meetingDaysList", max_length=7)


class LiveSectionIn(_Live):
    type: str = Field(max_length=16)
    section_number: str = Field(alias="sectionNumber", max_length=16)
    meetings: list[LiveMeetingIn] = Field(
        default_factory=list, alias="classMeetings", max_length=20
    )


class LivePackageStatusIn(_Live):
    status: str | None = Field(None, max_length=32)
    available_seats: int | None = Field(None, alias="availableSeats")
    waitlist_total: int | None = Field(None, alias="waitlistTotal")


class LivePackageIdIn(_Live):
    package_id: str | None = Field(None, alias="packageId", max_length=32)


class LivePackageIn(_Live):
    term_code: str = Field(alias="termCode", pattern=r"^\d{4}$")
    subject_code: str = Field(alias="subjectCode", pattern=r"^\d{1,6}$")
    course_id: str = Field(alias="courseId", pattern=r"^\d{1,8}$")
    class_number: int = Field(alias="enrollmentClassNumber", ge=1, le=999999)
    status: LivePackageStatusIn = Field(
        default_factory=LivePackageStatusIn, alias="packageEnrollmentStatus"
    )
    unique_id: LivePackageIdIn = Field(
        default_factory=LivePackageIdIn, alias="enrollmentPackageUniqueId"
    )
    sections: list[LiveSectionIn] = Field(default_factory=list, max_length=10)


class LiveCourseIn(_Live):
    term_code: str = Field(pattern=r"^\d{4}$")
    subject_code: str = Field(pattern=r"^\d{1,6}$")
    course_id: str = Field(pattern=r"^\d{1,8}$")
    designation: str = Field(min_length=1, max_length=40)
    title: str = Field("", max_length=200)


class CourseResultIn(_In):
    expected_version: int = Field(ge=1)
    outcome: Literal["found", "not_found", "error"]
    course: LiveCourseIn | None = None
    packages: list[LivePackageIn] = Field(default_factory=list, max_length=500)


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
    # Default semester for course searches: "1272" Fall 2026, "1274" Spring 2027, null unset.
    course_term: Literal["1272", "1274"] | None = None


class StatusOut(BaseModel):
    user: str
    extraction: Literal["offline_rules", "anthropic"]
    decisions: Literal["offline_rules", "jev"]
    course_source: str
    fixtures: bool
    watcher: bool
