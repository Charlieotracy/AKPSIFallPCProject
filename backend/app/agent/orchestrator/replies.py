"""Assistant reply wording (P4). Deterministic templates, no LLM call.

Replies are built only from schema-shaped params, never from the user's message text. A UHS
visit reason therefore can't be echoed back or end up in a log through a reply.
"""

from __future__ import annotations

from datetime import datetime, time

from .schemas import (
    CENTRAL,
    CbtfParams,
    CoursesParams,
    Kind,
    Module,
    TicketsParams,
    UhsParams,
    _Params,
)

MODULE_CHOICES: tuple[Module, ...] = ("courses", "uhs", "cbtf", "tickets")

CLARIFY_MODULE = "Is this about a course, a UHS appointment, a CBTF exam, or Badgers tickets?"
OUT_OF_SCOPE = (
    "I can help with courses, UHS appointments, CBTF exams, and Badgers tickets. "
    "That one's outside what I can do."
)
REPHRASE = "I couldn't make sense of that one. Could you say it another way?"

# One question per (module, missing field). Field names come from missing_fields().
FOLLOW_UP_QUESTIONS: dict[tuple[Module, str], str] = {
    ("courses", "course"): (
        "Which course? A course number like CS 354 or a topic like intro psych both work."
    ),
    ("uhs", "category"): (
        "What type of UHS appointment is it, for example primary care, an immunization, "
        "or mental health? You don't need to share any details."
    ),
    ("cbtf", "course"): "Which course is the exam for?",
    ("tickets", "sport"): "Which sport: football, men's basketball, or women's basketball?",
    ("tickets", "game"): "Which game? An opponent or a date works.",
}

# Asked at most once, when every required field is there but Jev `ready` confidently says no.
REFINE_QUESTIONS: dict[Module, str] = {
    "courses": "Which term, and are there days or times that work best?",
    "uhs": "When works for you? A day or a time range is enough.",
    "cbtf": "Which day or time works best for you?",
    "tickets": "How many tickets, and is there a price limit?",
}

_DAY_NAMES = {
    "mon": "Mon",
    "tue": "Tue",
    "wed": "Wed",
    "thu": "Thu",
    "fri": "Fri",
    "sat": "Sat",
    "sun": "Sun",
}
_SPORT_NAMES = {
    "football": "football",
    "mens_basketball": "men's basketball",
    "womens_basketball": "women's basketball",
}
UHS_PHONE = "608-265-5600"


def follow_up(module: Module, missing: list[str]) -> str:
    return " ".join(FOLLOW_UP_QUESTIONS[(module, name)] for name in missing)


def confirmation(module: Module, kind: Kind, params: _Params) -> str:
    """What the assistant understood, plus what happens next."""
    match params:
        case CoursesParams():
            summary, next_step = _courses(params), _COURSES_NEXT[kind]
        case CbtfParams():
            summary, next_step = _cbtf(params), _CBTF_NEXT[kind]
        case UhsParams():
            summary, next_step = _uhs(params), _UHS_NEXT[kind]
            if params.category == "other":
                next_step += f" Some appointment types can only be booked by phone at {UHS_PHONE}."
        case TicketsParams():
            summary, next_step = _tickets(params), _TICKETS_NEXT[kind]
        case _:
            raise TypeError(f"no reply template for {type(params).__name__} ({module})")
    return f"Got it: {summary}. {next_step}"


_COURSES_NEXT: dict[str, str] = {
    "search": "I'll look for open sections.",
    "watch": "I'll let you know when a seat opens.",
    "book": "I'll find sections, and nothing gets enrolled until you confirm.",
}
_CBTF_NEXT: dict[str, str] = {
    "search": "I'll look for open sessions.",
    "watch": "I'll let you know when a session opens up.",
    "book": "I'll find open sessions, and nothing gets booked until you confirm.",
}
# This build doesn't automate MyUHS or read ticket listings (see services/context.py HANDOFFS),
# so these promise only what happens next: the right official next step.
_UHS_NEXT: dict[str, str] = {
    "search": "I'll point you to the right way to find an opening.",
    "watch": "I'll point you to the right way to find an opening.",
    "book": "I'll point you to the right way to book it; nothing is booked without you.",
}
_TICKETS_NEXT: dict[str, str] = {
    "search": "I'll point you to the official ticket options. I never buy tickets.",
    "watch": "I'll point you to the official ticket options. I never buy tickets.",
}


def _courses(p: CoursesParams) -> str:
    what = p.course or p.keywords or "a course"
    if p.open_only:
        what = f"open sections of {what}"
    if p.section:
        what += f" {p.section}"
    parts = [what]
    if p.term:
        parts.append(f"for {p.term}")
    if p.days:
        parts.append("on " + "/".join(_DAY_NAMES[d] for d in p.days))
    if p.earliest_time and p.latest_time:
        parts.append(f"between {_clock(p.earliest_time)} and {_clock(p.latest_time)}")
    elif p.earliest_time:
        parts.append(f"starting after {_clock(p.earliest_time)}")
    elif p.latest_time:
        parts.append(f"ending by {_clock(p.latest_time)}")
    return " ".join(parts)


def _cbtf(p: CbtfParams) -> str:
    exam = p.exam or "exam"
    return _with_when(f"your {p.course} {exam} at the CBTF", p.earliest, p.latest)


def _uhs(p: UhsParams) -> str:
    if p.category in (None, "other"):
        what = "a UHS appointment"
    else:
        what = f"a UHS {p.category.replace('_', ' ')} appointment"
    return _with_when(what, p.earliest, p.latest)


def _tickets(p: TicketsParams) -> str:
    sport = _SPORT_NAMES[p.sport] if p.sport else "Badgers"
    noun = "ticket" if p.quantity == 1 else "tickets"
    text = f"{p.quantity} {sport} {noun}"
    if p.opponent:
        text += f" vs {p.opponent}"
    if p.game_date:
        text += f" on {_day(p.game_date)}"
    if p.max_price is not None:
        text += f", up to {_money(p.max_price)} each"
    return text


def _with_when(what: str, earliest: datetime | None, latest: datetime | None) -> str:
    when = _when(earliest, latest)
    return f"{what} {when}" if when else what


def _when(earliest: datetime | None, latest: datetime | None) -> str | None:
    start = earliest.astimezone(CENTRAL) if earliest else None
    end = latest.astimezone(CENTRAL) if latest else None
    if start and end and start.date() == end.date():
        day = _day(start)
        starts_at_midnight = start.time() == time(0, 0)
        ends_at_midnight = (end.hour, end.minute) == (23, 59)
        if starts_at_midnight and ends_at_midnight:
            return f"on {day}"
        if ends_at_midnight:
            return f"on {day} after {_clock(start.time())}"
        if starts_at_midnight:
            return f"on {day} before {_clock(end.time())}"
        return f"on {day} between {_clock(start.time())} and {_clock(end.time())}"
    if start and end:
        return f"between {_day(start)} {_clock(start.time())} and {_day(end)} {_clock(end.time())}"
    if start:
        return f"after {_day(start)} {_clock(start.time())}"
    if end:
        return f"before {_day(end)} {_clock(end.time())}"
    return None


def _day(value) -> str:
    # Built by hand: %-d isn't portable to Windows.
    return f"{value:%a} {value:%b} {value.day}"


def _clock(value: time) -> str:
    hour = value.hour % 12 or 12
    suffix = "AM" if value.hour < 12 else "PM"
    return f"{hour} {suffix}" if value.minute == 0 else f"{hour}:{value.minute:02d} {suffix}"


def _money(value: float) -> str:
    return f"${value:.0f}" if value == int(value) else f"${value:.2f}"
