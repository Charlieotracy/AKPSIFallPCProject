"""Live course data, fetched by the extension in the user's browser (COURSE_SOURCE=browser).

The backend cannot call public.enroll.wisc.edu (CloudFront returns 403 to server clients,
docs/course-api.md), so it never does. It tells the extension what to look up, and ranks the
packages the extension posts back with the same code that ranks the fixture catalog.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from .packages import Section, parse_package

# Live meeting times are milliseconds on 1970-01-01 in America/Chicago, which is CST (UTC-6):
# a 1:20 PM lecture arrives as 69600000 (19:20 UTC). Checked against the captured E C E 230
# data: the lecture lands on 1:20 PM and the final on 2:45-4:45 PM, both standard UW slots.
LIVE_TIME_OFFSET_MS = 6 * 3600 * 1000

_TERM = re.compile(r"(fall|spring|summer)\s*(\d{4})", re.IGNORECASE)
_SEASON_DIGIT = {"fall": 2, "spring": 4, "summer": 6}


def term_code(season: str, year: int) -> str:
    """'fall', 2026 -> '1272'. 1 + two digits of the academic year's end + season digit.

    Matches both codes the team has seen: 1272 (Fall 2026, live) and 1274 (Spring 2027).
    """
    academic_year_end = year + 1 if season == "fall" else year
    return f"1{academic_year_end % 100:02d}{_SEASON_DIGIT[season]}"


def resolve_term(requested: str | None, today: date) -> tuple[str, str]:
    """(term code, term name) for 'Spring 2027', or the term in session today when unnamed."""
    match = _TERM.search(requested or "")
    if match:
        season, year = match.group(1).lower(), int(match.group(2))
    elif today.month >= 9:
        season, year = "fall", today.year
    elif today.month <= 5:
        season, year = "spring", today.year
    else:
        season, year = "summer", today.year
    return term_code(season, year), f"{season.capitalize()} {year}"


def parse_live_packages(
    packages: list[dict[str, Any]], *, designation: str, title: str
) -> list[Section]:
    return [
        parse_package(p, designation=designation, title=title, time_offset_ms=LIVE_TIME_OFFSET_MS)
        for p in packages
    ]
