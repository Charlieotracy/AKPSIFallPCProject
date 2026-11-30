"""Read the saved PrairieTest fixture the way the extension adapter does (data-* attributes),
so backend tests post the same candidates the real side panel would."""

from __future__ import annotations

import re
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
_EXAM = re.compile(
    r'<section class="exam" data-course="([^"]+)" data-exam="([^"]+)">(.*?)</section>', re.DOTALL
)
_ROW = re.compile(
    r'<tr class="slot" data-slot-id="([^"]+)" data-start="([^"]+)" data-end="([^"]+)" '
    r'data-location="([^"]+)" data-seats="(\d+)">\s*<td class="when">([^<]+)</td>'
)


def exam_slots() -> list[dict]:
    return parse_exam_slots((FIXTURES / "prairietest" / "exam-slots.html").read_text("utf-8"))


def parse_exam_slots(html: str) -> list[dict]:
    out = []
    for course, exam, body in _EXAM.findall(html):
        for slot_id, start, end, location, seats, when in _ROW.findall(body):
            out.append(
                {
                    "external_id": slot_id,
                    "label": when.strip(),
                    "course": course,
                    "exam": exam,
                    "starts_at": start,
                    "ends_at": end,
                    "location": location,
                    "seats_left": int(seats),
                }
            )
    return out


def confirmation_for(slot: dict) -> dict:
    """What the fixture's confirmation view shows for `slot` (mirrors its inline script)."""
    digits = re.sub(r"[^0-9]", "", slot["external_id"])
    return {
        "confirmation_code": "PTF-" + digits[-8:],
        "course": slot["course"],
        "exam": slot["exam"],
        "starts_at": slot["starts_at"],
        "ends_at": slot["ends_at"],
        "location": slot["location"],
    }
