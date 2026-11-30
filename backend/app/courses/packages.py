"""Parse public enroll API `enrollmentPackages` objects (docs/course-api.md) into Sections.

Same fields the Java Watch Service reads. Unknown statuses map to "UNKNOWN".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Any

KNOWN_STATUSES = frozenset({"OPEN", "CLOSED", "WAITLISTED"})
_DAY_CODES = {
    "MONDAY": "mon",
    "TUESDAY": "tue",
    "WEDNESDAY": "wed",
    "THURSDAY": "thu",
    "FRIDAY": "fri",
    "SATURDAY": "sat",
    "SUNDAY": "sun",
}


@dataclass(frozen=True)
class Meeting:
    days: tuple[str, ...]  # "mon".."sun"
    start: time
    end: time


@dataclass(frozen=True)
class Section:
    """One enrollment package (a lecture, or lecture + discussion)."""

    term_code: str
    subject_code: str
    course_id: str
    designation: str  # "COMP SCI 577"
    title: str
    class_number: int  # enrollmentClassNumber
    package_id: str  # "001" or "001-301"
    status: str  # OPEN / CLOSED / WAITLISTED / UNKNOWN
    open_seats: int
    waitlist_total: int
    section_names: tuple[str, ...]  # ("LEC 001", "DIS 301")
    meetings: tuple[Meeting, ...]

    @property
    def watch_key(self) -> str:
        return f"{self.term_code}:{self.class_number}"

    @property
    def is_open(self) -> bool:
        return self.status == "OPEN" and self.open_seats > 0


def _ms_to_time(value: Any, offset_ms: int = 0) -> time | None:
    if not isinstance(value, int):
        return None
    value -= offset_ms
    if not 0 <= value < 24 * 3600 * 1000:
        return None
    minutes = value // 60000
    return time(minutes // 60, minutes % 60)


def parse_package(
    pkg: dict[str, Any], *, designation: str, title: str, time_offset_ms: int = 0
) -> Section:
    """`time_offset_ms` is subtracted from meeting times: 0 for the fixture catalog (local
    midnight), app.courses.live.LIVE_TIME_OFFSET_MS for the live API."""
    status_obj = pkg.get("packageEnrollmentStatus") or {}
    status = str(status_obj.get("status") or "UNKNOWN").upper()
    if status not in KNOWN_STATUSES:
        status = "UNKNOWN"
    names: list[str] = []
    meetings: list[Meeting] = []
    for section in pkg.get("sections") or []:
        names.append(f"{section.get('type', '?')} {section.get('sectionNumber', '?')}")
        for meeting in section.get("classMeetings") or []:
            if meeting.get("meetingType") != "Class":
                continue
            start = _ms_to_time(meeting.get("meetingTimeStart"), time_offset_ms)
            end = _ms_to_time(meeting.get("meetingTimeEnd"), time_offset_ms)
            days = tuple(
                _DAY_CODES[d] for d in meeting.get("meetingDaysList") or [] if d in _DAY_CODES
            )
            if start and end and days:
                meetings.append(Meeting(days=days, start=start, end=end))
    unique = pkg.get("enrollmentPackageUniqueId") or {}
    return Section(
        term_code=str(pkg["termCode"]),
        subject_code=str(pkg["subjectCode"]),
        course_id=str(pkg["courseId"]),
        designation=designation,
        title=title,
        class_number=int(pkg["enrollmentClassNumber"]),
        package_id=str(unique.get("packageId") or pkg.get("id")),
        status=status,
        open_seats=max(int(status_obj.get("availableSeats") or 0), 0),
        waitlist_total=max(int(status_obj.get("waitlistTotal") or 0), 0),
        section_names=tuple(names),
        meetings=tuple(meetings),
    )
