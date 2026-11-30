"""Course data source. Only the fixture catalog exists in this build.

The live public enroll API is not called: UW's CloudFront returns 403 to server clients and we
have no DoIT permission yet (docs/course-api.md). `FixtureCourseSource` reads
fixtures/courses/catalog.json and keeps an in-memory seat overlay so a demo (or a test) can
open a seat with POST /dev/fixtures/seats. Restarting the backend resets the overlay.
"""

from __future__ import annotations

import copy
import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .packages import Section, parse_package

REPO_FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"

# Common short forms -> the subject abbreviation the enroll API uses.
SUBJECT_ALIASES = {
    "CS": "COMP SCI",
    "COMPSCI": "COMP SCI",
    "COMP SCI": "COMP SCI",
    "ECE": "E C E",
    "E C E": "E C E",
    "MATH": "MATH",
    "PSYCH": "PSYCH",
    "PSYCHOLOGY": "PSYCH",
    "STAT": "STAT",
    "ECON": "ECON",
}
_COURSE = re.compile(r"^\s*([A-Za-z][A-Za-z &]*?)\s*(\d{3})\s*$")
SECTION_TYPES = {
    "lec": "LEC",
    "lecture": "LEC",
    "dis": "DIS",
    "disc": "DIS",
    "discussion": "DIS",
    "lab": "LAB",
    "laboratory": "LAB",
    "sem": "SEM",
    "seminar": "SEM",
}
_SECTION = re.compile(r"^\s*([A-Za-z]+)\.?\s*#?\s*(\d{1,3})\s*$")


class CourseSourceError(Exception):
    """The source could not answer (a live API outage would raise this)."""


@dataclass(frozen=True)
class CourseInfo:
    term_code: str
    term_name: str
    subject_code: str
    course_id: str
    designation: str
    title: str


def normalize_designation(text: str) -> str | None:
    """'cs 577' -> 'COMP SCI 577'. None when it doesn't look like a course number."""
    match = _COURSE.match(text or "")
    if not match:
        return None
    subject = re.sub(r"\s+", " ", match.group(1).strip().upper())
    subject = SUBJECT_ALIASES.get(subject, SUBJECT_ALIASES.get(subject.replace(" ", ""), subject))
    return f"{subject} {match.group(2)}"


def normalize_section(text: str | None) -> str | None:
    """'lecture 1' / 'Lec 001' / 'LEC001' -> 'LEC 001'. None when it isn't a section name."""
    match = _SECTION.match(text or "")
    if not match:
        return None
    kind = SECTION_TYPES.get(match.group(1).lower())
    return f"{kind} {int(match.group(2)):03d}" if kind else None


class FixtureCourseSource:
    name = "fixture"

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or REPO_FIXTURES / "courses" / "catalog.json"
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.term_code: str = raw["termCode"]
        self.term_name: str = raw["termName"]
        self._courses: list[dict[str, Any]] = raw["courses"]
        self._lock = threading.Lock()
        self._overrides: dict[tuple[str, int], int] = {}

    # --- lookups -------------------------------------------------------------------------

    def find_courses(self, course: str | None, keywords: str | None) -> list[CourseInfo]:
        wanted = normalize_designation(course) if course else None
        hits = []
        for c in self._courses:
            designation = c["courseDesignation"]
            if wanted:
                if designation == wanted:
                    hits.append(c)
            elif keywords:
                needle = keywords.lower().strip()
                haystack = [c["title"].lower(), *[a.lower() for a in c.get("aliases", [])]]
                if any(needle in h or h in needle for h in haystack):
                    hits.append(c)
        return [self._info(c) for c in hits]

    def get_course(self, subject_code: str, course_id: str) -> CourseInfo | None:
        for c in self._courses:
            if c["subject"]["subjectCode"] == subject_code and c["courseId"] == course_id:
                return self._info(c)
        return None

    def packages(self, term_code: str, subject_code: str, course_id: str) -> list[Section]:
        """All packages for a course, like GET enrollmentPackages/{term}/{subject}/{course}."""
        for c in self._courses:
            if (
                c["termCode"] == term_code
                and c["subject"]["subjectCode"] == subject_code
                and c["courseId"] == course_id
            ):
                return [
                    parse_package(
                        self._with_override(p), designation=c["courseDesignation"], title=c["title"]
                    )
                    for p in c["packages"]
                ]
        return []

    # --- demo controls (POST /dev/fixtures/seats) ----------------------------------------

    def set_open_seats(self, term_code: str, class_number: int, seats: int) -> bool:
        if not any(
            p["termCode"] == term_code and p["enrollmentClassNumber"] == class_number
            for c in self._courses
            for p in c["packages"]
        ):
            return False
        with self._lock:
            self._overrides[(term_code, class_number)] = max(seats, 0)
        return True

    def reset(self) -> None:
        with self._lock:
            self._overrides.clear()

    def _with_override(self, pkg: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            seats = self._overrides.get((pkg["termCode"], pkg["enrollmentClassNumber"]))
        if seats is None:
            return pkg
        pkg = copy.deepcopy(pkg)
        status = pkg["packageEnrollmentStatus"]
        status["availableSeats"] = seats
        status["status"] = "OPEN" if seats > 0 else "CLOSED"
        return pkg

    def _info(self, c: dict[str, Any]) -> CourseInfo:
        return CourseInfo(
            term_code=c["termCode"],
            term_name=self.term_name,
            subject_code=c["subject"]["subjectCode"],
            course_id=c["courseId"],
            designation=c["courseDesignation"],
            title=c["title"],
        )
