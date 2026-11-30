"""Semesters course search supports, and reading a semester out of text.

Only two terms are offered: Fall 2026 (1272) and Spring 2027 (1274); both returned live UW
course data in browser QA on 2026-11-30. Spring 2027 is also the fixture catalog's term.
Anything else named in a message is kept as written and answered honestly as unavailable,
never mapped to another term.
"""

from __future__ import annotations

import re
from typing import Literal

from .live import term_code

TermCode = Literal["1272", "1274"]
SUPPORTED_TERMS: dict[str, str] = {"1272": "Fall 2026", "1274": "Spring 2027"}

# "Spring 2027", "spring 27", "Fall '26", "fall26"
_TERM = re.compile(r"\b(fall|spring|summer)\s*'?\s*(20\d{2}|\d{2})\b", re.IGNORECASE)


def parse_term(text: str | None) -> tuple[str, str] | None:
    """(code, canonical name) of the semester named in `text`, supported or not; else None."""
    match = _TERM.search(text or "")
    if not match:
        return None
    season, digits = match.group(1).lower(), int(match.group(2))
    year = digits if digits >= 2000 else 2000 + digits
    return term_code(season, year), f"{season.capitalize()} {year}"


def unsupported_message(name: str) -> str:
    names = " and ".join(SUPPORTED_TERMS.values())
    return f"Course search covers {names} right now; {name} isn't available."
