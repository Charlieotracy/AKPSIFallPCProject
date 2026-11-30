"""Offline mode: deterministic parameter extraction and Jev-shaped decisions, no network.

Used when no LLM key is configured (extraction) and when no Jev credentials are configured
(decisions). Both are rule-based, so the demo and the tests give the same answer every run.

- `OfflineLLM` stands in for `anthropic.AsyncAnthropic` in `extract()`: it implements the one
  call extract() makes (`beta.messages.parse`) and answers with the module's extraction model.
  extract() and the chat pipeline therefore run unchanged in offline mode.
- `OfflineDecider` has the `Decider` signature. It answers `route` from weighted keywords
  (confident only when one module clearly wins), `ready` true (missing_fields() already gates
  required fields), and delegates the page questions to HeuristicFallback.

Nothing here logs message text.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from typing import Any

from app.agent.jev import Decision, HeuristicFallback, Question
from app.agent.orchestrator.schemas import (
    CENTRAL,
    EXTRACTION_MODELS,
    CbtfParams,
    CoursesParams,
    TicketsParams,
    UhsParams,
)
from app.courses.source import normalize_section

OFFLINE_MODEL = "offline-rules-v1"

# --- shared parsing helpers ---------------------------------------------------------------

_SUBJECTS = r"comp\s*sci|compsci|cs|e\s*c\s*e|ece|math|psych|stat|econ|chem|physics|bio(?:logy)?"
_COURSE_RE = re.compile(rf"\b({_SUBJECTS})\s*-?\s*(\d{{3}})\b", re.IGNORECASE)
_UPPER_COURSE_RE = re.compile(r"\b([A-Z]{2,8})\s*(\d{3})\b")
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_WEEKDAY_RE = re.compile(
    r"\b(mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?s?\b", re.IGNORECASE
)
_DAY_CODES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
        start=1,
    )
}
_MONTH_DATE_RE = re.compile(
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?"
    r"(?:,?\s+(20\d\d))?\b",
    re.IGNORECASE,
)
_NUMERIC_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(20\d\d))?\b")
_TIME = r"(noon|\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.)?)"
_AFTER_RE = re.compile(
    rf"\b(?:after|from|at or after|starting at|no \w+ before)\s+{_TIME}", re.IGNORECASE
)
_BEFORE_RE = re.compile(rf"\b(?:before|by|until|no later than|ending by)\s+{_TIME}", re.IGNORECASE)
_BETWEEN_RE = re.compile(rf"\bbetween\s+{_TIME}\s+(?:and|-|to)\s+{_TIME}", re.IGNORECASE)


def _course(text: str) -> str | None:
    match = _COURSE_RE.search(text) or _UPPER_COURSE_RE.search(text)
    if not match:
        return None
    subject = re.sub(r"\s+", " ", match.group(1).strip().upper())
    return f"{subject} {match.group(2)}"


def _parse_clock(token: str) -> time | None:
    token = token.strip().lower().replace(".", "")
    if token == "noon":
        return time(12)
    match = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", token)
    if not match:
        return None
    hour, minute, suffix = int(match.group(1)), int(match.group(2) or 0), match.group(3)
    if hour > 23 or minute > 59:
        return None
    if suffix == "pm" and hour < 12:
        hour += 12
    elif suffix == "am" and hour == 12:
        hour = 0
    elif suffix is None and 1 <= hour <= 6:
        hour += 12  # "after 2" means 2 PM for classes, exams and appointments
    return time(hour, minute)


def _time_bounds(text: str) -> tuple[time | None, time | None]:
    between = _BETWEEN_RE.search(text)
    if between:
        start, end = _parse_clock(between.group(1)), _parse_clock(between.group(2))
        if start and end and end <= start and end.hour < 12:
            end = time(end.hour + 12, end.minute)
        return start, end
    after, before = _AFTER_RE.search(text), _BEFORE_RE.search(text)
    earliest = _parse_clock(after.group(1)) if after else None
    latest = _parse_clock(before.group(1)) if before else None
    lowered = text.lower()
    if earliest is None and latest is None:
        if "morning" in lowered:
            earliest, latest = time(7), time(12)
        elif "afternoon" in lowered:
            earliest, latest = time(12), time(17)
        elif "evening" in lowered:
            earliest, latest = time(17), time(22)
    return earliest, latest


def _weekdays(text: str) -> list[str]:
    days: list[str] = []
    lowered = text.lower()
    if re.search(r"\bmwf\b", lowered):
        days += ["mon", "wed", "fri"]
    if re.search(r"\b(tr|tth|tuth)\b", lowered):
        days += ["tue", "thu"]
    for match in _WEEKDAY_RE.finditer(text):
        code = match.group(1).lower()[:3]
        if code in _DAY_CODES and code not in days:
            days.append(code)
    return [d for d in _DAY_CODES if d in days]


def _date(text: str, now: datetime) -> date | None:
    today = now.astimezone(CENTRAL).date()
    lowered = text.lower()
    match = _MONTH_DATE_RE.search(text)
    if match:
        month, day = _MONTHS[match.group(1).lower()[:3]], int(match.group(2))
        return _resolve(today, month, day, match.group(3))
    match = _NUMERIC_DATE_RE.search(text)
    if match:
        return _resolve(today, int(match.group(1)), int(match.group(2)), match.group(3))
    if re.search(r"\btoday\b", lowered):
        return today
    if re.search(r"\btomorrow\b", lowered):
        return today + timedelta(days=1)
    for match in _WEEKDAY_RE.finditer(text):
        code = match.group(1).lower()[:3]
        if code in _DAY_CODES:
            delta = (_DAY_CODES.index(code) - today.weekday()) % 7
            return today + timedelta(days=delta)
    return None


def _resolve(today: date, month: int, day: int, year: str | None) -> date | None:
    try:
        if year:
            return date(int(year), month, day)
        candidate = date(today.year, month, day)
        return candidate if candidate >= today else date(today.year + 1, month, day)
    except ValueError:
        return None


def _window(text: str, now: datetime) -> tuple[datetime | None, datetime | None]:
    day = _date(text, now)
    start, end = _time_bounds(text)
    if day is None:
        return None, None
    earliest = datetime.combine(day, start or time(0, 0), tzinfo=CENTRAL)
    latest = datetime.combine(day, end or time(23, 59), tzinfo=CENTRAL)
    return earliest, latest


def _kind(text: str, module: str) -> str:
    lowered = text.lower()
    if re.search(
        r"\b(watch|notify|alert|monitor|ping me|tell me when|let me know when)\b", lowered
    ):
        return "watch"
    if module != "tickets" and re.search(
        r"\b(book|reserve|enroll|register|sign me up|schedule|get me)\b", lowered
    ):
        return "book"
    return "search"


# --- per-module extraction ----------------------------------------------------------------

_KEYWORD_FILLER = (
    {
        "a",
        "about",
        "after",
        "afternoon",
        "am",
        "an",
        "and",
        "any",
        "before",
        "between",
        "book",
        "can",
        "class",
        "classes",
        "course",
        "courses",
        "enroll",
        "evening",
        "fall",
        "find",
        "for",
        "i",
        "in",
        "know",
        "let",
        "look",
        "me",
        "morning",
        "mwf",
        "need",
        "noon",
        "notify",
        "of",
        "on",
        "only",
        "open",
        "please",
        "pm",
        "register",
        "search",
        "seat",
        "seats",
        "section",
        "sections",
        "show",
        "some",
        "spring",
        "summer",
        "tell",
        "that",
        "the",
        "to",
        "tr",
        "tth",
        "tuth",
        "want",
        "watch",
        "when",
        "with",
        "you",
    }
    | set(_WEEKDAYS)
    | set(_DAY_CODES)
    | {d + "s" for d in _WEEKDAYS}
)


def _courses(text: str) -> CoursesParams:
    course = _course(text)
    keywords = None
    if not course:
        words = [
            w
            for w in re.findall(r"[a-z]+", text.lower())
            if w not in _KEYWORD_FILLER and not (w.endswith("s") and w[:-1] in _KEYWORD_FILLER)
        ]
        words = [w for w in words if not w.isdigit()]
        if 1 <= len(words) <= 4:
            keywords = " ".join(words)
    term = re.search(r"\b(spring|fall|summer)\s+(20\d\d)\b", text, re.IGNORECASE)
    section = re.search(
        r"\b(lecture|lec|discussion|disc|dis|laboratory|lab|seminar|sem)\.?\s*#?\s*(\d{1,3})\b",
        text,
        re.IGNORECASE,
    )
    earliest, latest = _time_bounds(text)
    return CoursesParams(
        course=course,
        keywords=keywords,
        term=f"{term.group(1).capitalize()} {term.group(2)}" if term else None,
        section=normalize_section(f"{section.group(1)} {section.group(2)}") if section else None,
        open_only=_kind(text, "courses") != "watch"
        and bool(re.search(r"\b(open|available)\b|\bwith (open )?seats\b", text, re.IGNORECASE)),
        days=_weekdays(text),
        earliest_time=earliest,
        latest_time=latest,
    )


def _cbtf(text: str, now: datetime) -> CbtfParams:
    exam = None
    match = re.search(r"\b(midterm|final|exam|quiz)(?:\s*#?\s*(\d+))?\b", text, re.IGNORECASE)
    if match:
        exam = match.group(1).capitalize() + (f" {match.group(2)}" if match.group(2) else "")
    earliest, latest = _window(text, now)
    return CbtfParams(course=_course(text), exam=exam, earliest=earliest, latest=latest)


_UHS_CATEGORIES = [
    ("immunization", r"vaccin|immuniz|flu shot|booster|shot\b"),
    ("mental_health", r"mental|counsel|therap|anxiety|depress|stress"),
    ("sexual_health", r"\bsti\b|\bstd\b|contracept|sexual|birth control"),
    ("primary_care", r"primary care|sick|physical|check-?up|doctor|fever|cough|injur|sore"),
]


def _uhs(text: str, now: datetime) -> UhsParams:
    lowered = text.lower()
    category = next((c for c, pattern in _UHS_CATEGORIES if re.search(pattern, lowered)), None)
    earliest, latest = _window(text, now)
    return UhsParams(category=category, earliest=earliest, latest=latest)


_OPPONENTS = [
    "Ohio State",
    "Michigan State",
    "Michigan",
    "Minnesota",
    "Iowa",
    "Illinois",
    "Indiana",
    "Purdue",
    "Northwestern",
    "Nebraska",
    "Penn State",
    "Maryland",
    "Rutgers",
    "Oregon",
    "Washington",
    "USC",
    "UCLA",
    "Marquette",
    "Notre Dame",
]
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "a pair of": 2}


def _tickets(text: str, now: datetime) -> TicketsParams:
    lowered = text.lower()
    sport = None
    if "football" in lowered:
        sport = "football"
    elif re.search(r"\bwomen'?s\b.*basketball|\bwbb\b", lowered):
        sport = "womens_basketball"
    elif re.search(r"\bmen'?s\b.*basketball|\bmbb\b", lowered):
        sport = "mens_basketball"
    opponent = next((o for o in _OPPONENTS if o.lower() in lowered), None)
    quantity = 1
    match = re.search(r"\b(\d)\s+(?:[a-z']+\s+){0,3}tickets?\b", lowered)
    if match:
        quantity = min(max(int(match.group(1)), 1), 8)
    else:
        for word, n in _NUMBER_WORDS.items():
            if re.search(rf"\b{word}\s+(?:[a-z']+\s+){{0,3}}tickets?\b", lowered):
                quantity = n
    price = re.search(r"(?:\$|under\s+\$?|max\s+\$?|up to\s+\$?)(\d+(?:\.\d{1,2})?)", lowered)
    return TicketsParams(
        sport=sport,
        opponent=opponent,
        game_date=_date(text, now),
        quantity=quantity,
        max_price=float(price.group(1)) if price else None,
    )


def extract_offline(
    module: str, message: str, *, now: datetime | None = None, known_kind: str | None = None
):
    """The module's extraction model (kind + params) for `message`. Never raises on content."""
    now = now or datetime.now(CENTRAL)
    builders = {
        "courses": lambda: _courses(message),
        "cbtf": lambda: _cbtf(message, now),
        "uhs": lambda: _uhs(message, now),
        "tickets": lambda: _tickets(message, now),
    }
    params = builders[module]()
    kind = known_kind or _kind(message, module)
    if module == "tickets" and kind == "book":
        kind = "search"
    return EXTRACTION_MODELS[module](kind=kind, params=params)


class OfflineLLM:
    """Duck-typed stand-in for AsyncAnthropic, covering what extract() calls."""

    def __init__(self) -> None:
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))
        self._module_by_model = {model: module for module, model in EXTRACTION_MODELS.items()}

    async def _parse(self, *, messages: list[dict[str, Any]], output_format: type, **_: Any):
        turn = messages[0]["content"]
        message, known_kind, now = _split_user_turn(turn)
        module = self._module_by_model[output_format]
        parsed = extract_offline(module, message, now=now, known_kind=known_kind)
        return SimpleNamespace(
            stop_reason="end_turn", parsed_output=parsed, model=OFFLINE_MODEL, _request_id=None
        )

    async def close(self) -> None:
        return None


def _split_user_turn(turn: str) -> tuple[str, str | None, datetime | None]:
    """Undo orchestrator.extract.build_user_turn: (message, known kind, current time)."""
    start, end = turn.find("<message>\n"), turn.rfind("\n</message>")
    message = turn[start + len("<message>\n") : end] if start != -1 and end > start else turn
    known_kind = None
    known = re.search(r'<known>\n.*?"kind": "(\w+)"', turn, re.DOTALL)
    if known:
        known_kind = known.group(1)
    now = None
    stamp = re.match(r"Current time: \w+ (\d{4}-\d{2}-\d{2} \d{2}:\d{2})", turn)
    if stamp:
        now = datetime.strptime(stamp.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=CENTRAL)
    return message, known_kind, now


# --- decisions ----------------------------------------------------------------------------

_ROUTE_WEIGHTS: dict[str, list[tuple[str, int]]] = {
    "courses": [
        (r"\bsections?\b", 3),
        (r"\bseats?\b", 3),
        (r"\benroll", 3),
        (r"\bclass(es)?\b", 2),
        (r"\bcourses?\b", 2),
        (r"\blecture", 2),
        (r"\bwaitlist", 3),
        (r"\bintro\b", 1),
    ],
    "cbtf": [
        (r"\bcbtf\b", 6),
        (r"\bexams?\b", 4),
        (r"\bmidterms?\b", 4),
        (r"\bfinals?\b", 2),
        (r"\bquiz", 3),
        (r"prairie\s*test", 6),
        (r"testing (center|facility)", 5),
    ],
    "uhs": [
        (r"\buhs\b", 6),
        (r"\bdoctor\b", 4),
        (r"\bappointments?\b", 3),
        (r"\bclinic\b", 4),
        (r"\bsick\b", 4),
        (r"vaccin|immuniz|flu shot", 4),
        (r"counsel|therap|mental health", 4),
        (r"\bhealth\b", 2),
    ],
    "tickets": [
        (r"\btickets?\b", 5),
        (r"\bfootball\b", 4),
        (r"\bbasketball\b", 4),
        (r"\bhockey\b", 4),
        (r"\bbadgers\b", 2),
        (r"\bgame\b", 2),
    ],
}


def route_scores(message: str) -> dict[str, int]:
    lowered = message.lower()
    scores = {
        module: sum(w for pattern, w in weights if re.search(pattern, lowered))
        for module, weights in _ROUTE_WEIGHTS.items()
    }
    if _course(message):
        scores["courses"] += 2
    return scores


class OfflineDecider:
    """Rule-based answers in Decision form (source "llm_fallback", strategy "offline_rules")."""

    def __init__(self) -> None:
        self._heuristic = HeuristicFallback()

    def __call__(self, state: str | dict, questions: dict[str, Question]) -> dict[str, Decision]:
        return {name: self._answer(name, q, state) for name, q in questions.items()}

    def _answer(self, name: str, question: Question, state: str | dict) -> Decision:
        if name == "route":
            answer, confidence = self._route(str(state))
        elif name == "ready":
            answer, confidence = True, 0.9
        else:
            decision = self._heuristic.classify(name, question, state)
            answer, confidence = decision.answer, decision.confidence
        return Decision(
            question=name,
            kind=question.type,
            answer=answer,
            confidence=confidence,
            source="llm_fallback",
            raw={"strategy": "offline_rules"},
        )

    @staticmethod
    def _route(message: str) -> tuple[str, float]:
        scores = route_scores(message)
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        (best, top), (_, second) = ranked[0], ranked[1]
        if top == 0:
            return "other", 0.85
        if top - second >= 2:
            return best, 0.9
        return best, 0.5  # close call: below the 0.8 threshold, so the user picks
