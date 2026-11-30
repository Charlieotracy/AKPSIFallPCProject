"""Preference ranking for candidates. Deterministic rules first; Jev `rank_fit` blends in
when a Jev provider answered (see blend_jev_fit). Every score is 0..1 with short reasons the
side panel shows on the card.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Any

from app.agent.jev import get_question

from .packages import Section

log = logging.getLogger(__name__)

WINDOWS = {
    "morning": (time(7), time(12)),
    "afternoon": (time(12), time(17)),
    "evening": (time(17), time(22)),
}
DAY_LABEL = {
    "mon": "Mon",
    "tue": "Tue",
    "wed": "Wed",
    "thu": "Thu",
    "fri": "Fri",
    "sat": "Sat",
    "sun": "Sun",
}
MAX_JEV_CANDIDATES = 8


@dataclass(frozen=True)
class Preferences:
    preferred_time: str = "any"  # any | morning | afternoon | evening
    avoid_fridays: bool = False


@dataclass
class Scored:
    fit: float
    reasons: list[str] = field(default_factory=list)
    fit_source: str = "rules"


def clock(value: time) -> str:
    hour = value.hour % 12 or 12
    suffix = "AM" if value.hour < 12 else "PM"
    return f"{hour}:{value.minute:02d} {suffix}"


def _parse_time(value: Any) -> time | None:
    if not value:
        return None
    try:
        return time.fromisoformat(str(value))
    except ValueError:
        return None


def _in_window(start: time, window: str) -> bool:
    lo, hi = WINDOWS[window]
    return lo <= start < hi


def score_section(section: Section, params: dict[str, Any], prefs: Preferences) -> Scored:
    reasons: list[str] = []
    if section.is_open:
        availability = 1.0
        reasons.append(f"Open: {section.open_seats} seat{'s' if section.open_seats != 1 else ''}")
    elif section.status == "WAITLISTED":
        availability = 0.35
        reasons.append(f"Waitlist ({section.waitlist_total} waiting)")
    else:
        availability = 0.0
        reasons.append("Full right now")

    meetings = section.meetings
    constraint_parts: list[float] = []
    wanted_days = set(params.get("days") or [])
    if wanted_days and meetings:
        days = {d for m in meetings for d in m.days}
        ok = days <= wanted_days
        constraint_parts.append(1.0 if ok else len(days & wanted_days) / len(days))
        if not ok:
            reasons.append("Meets on days you didn't ask for")
    earliest, latest = (
        _parse_time(params.get("earliest_time")),
        _parse_time(params.get("latest_time")),
    )
    if (earliest or latest) and meetings:
        ok = all(
            (not earliest or m.start >= earliest) and (not latest or m.end <= latest)
            for m in meetings
        )
        constraint_parts.append(1.0 if ok else 0.0)
        reasons.append("Within your time range" if ok else "Outside your time range")
    constraints = sum(constraint_parts) / len(constraint_parts) if constraint_parts else 1.0

    pref_parts: list[float] = []
    if prefs.preferred_time != "any" and meetings:
        share = sum(_in_window(m.start, prefs.preferred_time) for m in meetings) / len(meetings)
        pref_parts.append(share)
        if share == 1:
            reasons.append(f"{prefs.preferred_time.capitalize()}, matches your preference")
        elif share == 0:
            reasons.append(f"Not in the {prefs.preferred_time}")
        else:
            reasons.append(f"Partly in the {prefs.preferred_time}")
    if prefs.avoid_fridays and meetings:
        on_friday = any("fri" in m.days for m in meetings)
        pref_parts.append(0.0 if on_friday else 1.0)
        if on_friday:
            reasons.append("Meets on Friday")
    preference = sum(pref_parts) / len(pref_parts) if pref_parts else 1.0

    fit = 0.4 * availability + 0.3 * constraints + 0.3 * preference
    return Scored(fit=round(fit, 4), reasons=reasons)


def score_slot(
    starts_at: datetime,
    seats_left: int | None,
    params: dict[str, Any],
    prefs: Preferences,
    *,
    local_start: time,
) -> Scored:
    reasons: list[str] = []
    availability = 1.0 if (seats_left is None or seats_left > 0) else 0.0
    if seats_left is not None:
        reasons.append(f"{seats_left} seat{'s' if seats_left != 1 else ''} left")
    preference = 1.0
    if prefs.preferred_time != "any":
        preference = 1.0 if _in_window(local_start, prefs.preferred_time) else 0.3
        if preference == 1.0:
            reasons.append(f"{prefs.preferred_time.capitalize()}, matches your preference")
    if prefs.avoid_fridays and starts_at.weekday() == 4:
        preference *= 0.3
        reasons.append("On a Friday")
    if params.get("earliest") or params.get("latest"):
        reasons.append("Within your requested time")
    return Scored(fit=round(0.5 * availability + 0.5 * preference, 4), reasons=reasons)


def section_label(section: Section) -> str:
    parts = [f"{section.designation} {' + '.join(section.section_names)}"]
    for m in section.meetings[:1]:
        days = "/".join(DAY_LABEL[d] for d in m.days)
        parts.append(f"{days} {clock(m.start)}–{clock(m.end)}")
    return " · ".join(parts)


async def blend_jev_fit(
    decider, *, enabled: bool, state: dict[str, Any], items: list[tuple[str, Scored]]
) -> None:
    """Ask Jev `rank_fit` for the top candidates in one call and blend 50/50 with the rules.

    `items` is (summary, Scored) in rule order; Scored objects are updated in place. Skipped
    when no Jev provider is configured. Any failure or non-Jev answer keeps the rule score:
    ranking must never block a search.
    """
    if not enabled or not items:
        return
    top = items[:MAX_JEV_CANDIDATES]
    questions = {
        f"fit_{i}": get_question(
            "rank_fit",
            instructions=(
                f"Score how well candidate {i} fits the user's request and preferences, from "
                f"0 (bad fit) to 1 (ideal). Candidate {i}: {summary}"
            ),
        )
        for i, (summary, _) in enumerate(top, start=1)
    }
    try:
        decisions = await asyncio.to_thread(decider, state, questions)
    except Exception as exc:  # noqa: BLE001 - provider or shape errors fall back to rules
        log.warning("rank_fit failed: %s", type(exc).__name__)
        return
    for i, (_, scored) in enumerate(top, start=1):
        decision = decisions.get(f"fit_{i}")
        if decision is None or decision.source != "jev":
            continue
        try:
            jev = min(max(float(decision.answer), 0.0), 1.0)
        except (TypeError, ValueError):
            continue
        scored.fit = round(0.5 * scored.fit + 0.5 * jev, 4)
        scored.fit_source = "rules+jev"
