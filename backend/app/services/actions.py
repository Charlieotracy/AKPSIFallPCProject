"""Task actions after chat: run, adapter results, select, confirm, commit, verify.

Unlike app.services.tasks, functions here own their transactions (`async with session.begin()`),
because several of them read, call a decider or the course source outside any transaction,
then write. Every write re-checks the task's version through apply_transition, so a task that
changed in between raises VersionConflict instead of being overwritten.

Commit rule (team plan "Hard rules"): awaiting_confirm -> executing happens only in commit(),
in the same transaction that consumes a single-use confirm token bound to this user, task and
candidate. No model output can reach that edge.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.jev import get_question, passes_threshold
from app.agent.orchestrator.schemas import CENTRAL
from app.courses.live import parse_live_packages, resolve_term
from app.courses.packages import Section
from app.courses.ranking import (
    Preferences,
    Scored,
    blend_jev_fit,
    clock,
    score_section,
    score_slot,
    section_label,
)
from app.courses.source import CourseInfo, normalize_designation, normalize_section
from app.courses.terms import SUPPORTED_TERMS, parse_term, unsupported_message
from app.db.models import CandidateRow, ConfirmTokenRow, ReservationRow, TaskRow, WatchRow
from app.db.types import utcnow
from app.domain.errors import (
    CandidateNotFound,
    ConfirmationRequired,
    IllegalTransition,
    VersionConflict,
)
from app.domain.tasks import Kind, Module, ReasonCode, TaskStatus
from app.services.context import CBTF_FIXTURE_PATH, AppContext, handoff
from app.services.preferences import ranking_preferences
from app.services.tasks import apply_authorized_transition, apply_transition, load_task
from app.watchers.seats import create_watch, open_seats

log = logging.getLogger(__name__)

S, R = TaskStatus, ReasonCode


@dataclass
class ActionResult:
    task: TaskRow
    reply: str
    candidates: list[CandidateRow] = field(default_factory=list)
    handoff: dict[str, Any] | None = None
    adapter: dict[str, Any] | None = None
    watch: WatchRow | None = None
    reservation: ReservationRow | None = None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def _load_at(
    session: AsyncSession, user_id: str, task_id: uuid.UUID, version: int, *statuses: TaskStatus
) -> TaskRow:
    task = await load_task(session, user_id=user_id, task_id=task_id)
    if task.version != version:
        raise VersionConflict(f"task {task_id} is at version {task.version}")
    if statuses and TaskStatus(task.status) not in statuses:
        raise IllegalTransition(f"task is {task.status}, not {'/'.join(statuses)}")
    return task


async def _reload(session: AsyncSession, task: TaskRow) -> TaskRow:
    fresh = await load_task(session, user_id=task.user_id, task_id=task.id)
    if fresh.version != task.version:
        raise VersionConflict(f"task {task.id} changed during the action")
    return fresh


def _adapter(op: str) -> dict[str, Any]:
    return {"site": "prairietest_fixture", "op": op, "path": CBTF_FIXTURE_PATH}


async def list_candidates(session: AsyncSession, task: TaskRow) -> list[CandidateRow]:
    result = await session.execute(
        select(CandidateRow).where(CandidateRow.task_id == task.id).order_by(CandidateRow.rank)
    )
    return list(result.scalars())


async def _store_candidates(
    session: AsyncSession, task: TaskRow, rows: list[dict[str, Any]]
) -> list[CandidateRow]:
    now = utcnow()
    stored = []
    for rank, row in enumerate(rows, start=1):
        candidate = CandidateRow(
            id=uuid.uuid4(), task_id=task.id, user_id=task.user_id, rank=rank, created_at=now, **row
        )
        session.add(candidate)
        stored.append(candidate)
    await session.flush()
    return stored


# --- run -------------------------------------------------------------------------------


async def run(
    session: AsyncSession, ctx: AppContext, *, user_id: str, task_id: uuid.UUID, version: int
) -> ActionResult:
    """Start a ready task. What happens depends on module and kind (see each branch)."""
    async with session.begin():
        task = await _load_at(session, user_id, task_id, version, S.READY)
        module, kind = Module(task.module), Kind(task.kind)

        if module in (Module.UHS, Module.TICKETS):
            info = handoff(module.value)
            task = await apply_transition(
                session,
                task,
                to_status=S.HANDED_OFF,
                reason=R.NOT_BOOKABLE_ONLINE,
                values={"outcome": info},
            )
            return ActionResult(task=task, reply=str(info["message"]), handoff=info)

        if module is Module.CBTF:
            key = (
                "cbtf_watch"
                if kind is Kind.WATCH
                else (None if ctx.fixtures_enabled else "cbtf_live")
            )
            if key:
                info = handoff(key)
                task = await apply_transition(
                    session,
                    task,
                    to_status=S.HANDED_OFF,
                    reason=R.NOT_BOOKABLE_ONLINE,
                    values={"outcome": info},
                )
                return ActionResult(task=task, reply=str(info["message"]), handoff=info)
            task = await apply_transition(
                session, task, to_status=S.SEARCHING, reason=R.SEARCH_STARTED
            )
            return ActionResult(
                task=task,
                reply="Opening the exam-scheduling page (saved local fixture) to find sessions...",
                adapter=_adapter("search"),
            )

        # Courses.
        if ctx.live_courses:
            return await _start_live_course_search(session, task, kind)
        prefs = await ranking_preferences(session, user_id)
        courses = _find_courses(ctx, task.params)
        if kind is Kind.WATCH:
            return await _start_watch(session, ctx, task, courses)
        task = await apply_transition(session, task, to_status=S.SEARCHING, reason=R.SEARCH_STARTED)

    # Outside a transaction: read the source, rank, maybe ask Jev.
    try:
        sections = [
            section
            for course in courses
            for section in ctx.course_source.packages(
                course.term_code, course.subject_code, course.course_id
            )
        ]
        rows, summary = await _rank_sections(
            ctx,
            task.params,
            sections,
            prefs,
            term_name=courses[0].term_name if courses else "",
            where=f"in the {ctx.course_source.term_name} catalog (offline fixture data)",
            source="fixture",
        )
    except Exception:
        log.exception("course search failed task=%s", task.id)
        async with session.begin():
            task = await apply_transition(
                session,
                await _reload(session, task),
                to_status=S.FAILED,
                reason=R.INTERNAL_ERROR,
                values={"outcome": {"type": "error", "message": "Course search failed."}},
            )
        return ActionResult(task=task, reply="Course search failed. Please try again.")

    async with session.begin():
        task = await _reload(session, task)
        if not rows:
            message = _no_course_results(ctx, task.params, courses)
            to = S.DONE if kind is Kind.SEARCH else S.FAILED
            task = await apply_transition(
                session,
                task,
                to_status=to,
                reason=R.NO_RESULTS,
                values={"outcome": {"type": "no_results", "message": message}},
            )
            return ActionResult(task=task, reply=message)
        stored = await _store_candidates(session, task, rows)
        if kind is Kind.SEARCH:
            task = await apply_transition(session, task, to_status=S.DONE, reason=R.RESULTS_READY)
        else:
            task = await apply_transition(
                session, task, to_status=S.CANDIDATES, reason=R.CANDIDATES_READY
            )
        return ActionResult(task=task, reply=summary, candidates=stored)


def _find_courses(ctx: AppContext, params: dict[str, Any]) -> list[CourseInfo]:
    term = params.get("term")
    source = ctx.course_source
    if term and term.lower() != source.term_name.lower():
        return []
    return source.find_courses(params.get("course"), params.get("keywords"))[:3]


def _no_course_results(ctx: AppContext, params: dict[str, Any], courses: list[CourseInfo]) -> str:
    term = params.get("term")
    if term and term.lower() != ctx.course_source.term_name.lower():
        return f"The offline course catalog only covers {ctx.course_source.term_name}, not {term}."
    what = params.get("course") or params.get("keywords") or "that"
    if not courses:
        return f"I couldn't find {what} in the {ctx.course_source.term_name} fixture catalog."
    wanted = _wanted_section(params)
    if wanted:
        names = _section_names(ctx, courses)
        return f"{courses[0].designation} has no {wanted}. Its sections are: {', '.join(names)}."
    return f"No sections of {what} match those days and times."


def _wanted_section(params: dict[str, Any]) -> str | None:
    raw = params.get("section")
    return normalize_section(raw) or (raw.strip().upper() if raw else None)


def _section_names(ctx: AppContext, courses: list[CourseInfo]) -> list[str]:
    c = courses[0]
    packages = ctx.course_source.packages(c.term_code, c.subject_code, c.course_id)
    return [" + ".join(p.section_names) for p in packages]


def _tier(section: Section) -> int:
    """Availability first: open, then waitlisted, then full/unknown."""
    if section.is_open:
        return 0
    return 1 if section.status == "WAITLISTED" else 2


async def _rank_sections(
    ctx: AppContext,
    params: dict[str, Any],
    sections: list[Section],
    prefs: Preferences,
    *,
    term_name: str,
    where: str,
    source: str,
) -> tuple[list[dict[str, Any]], str]:
    """Rank sections from either source. `where` and `source` say which one, for the user."""
    wanted_section = _wanted_section(params)
    open_only = bool(params.get("open_only"))
    scored: list[tuple[Section, Scored]] = []
    for section in sections:
        if wanted_section and wanted_section not in section.section_names:
            continue
        scored.append((section, score_section(section, params, prefs)))
    scored.sort(key=lambda p: (-p[1].fit, -p[0].open_seats, section_label(p[0])))
    await blend_jev_fit(
        ctx.decider,
        enabled=ctx.jev_enabled,
        state={"request": params, "preferences": prefs.__dict__},
        items=[
            (f"{section_label(s)}; {s.status}; {s.open_seats} open seats", sc) for s, sc in scored
        ],
    )
    # Availability tier beats preference fit, so a full section is never ranked above an open
    # one. An explicit open-only request moves everything not open into "alternative".
    scored.sort(key=lambda p: (_tier(p[0]), -p[1].fit, -p[0].open_seats, section_label(p[0])))
    rows = []
    for s, sc in scored:
        group = "alternative" if open_only and not s.is_open else "result"
        rows.append(_section_row(s, sc, term_name=term_name, source=source, group=group))
    if not rows:
        return [], ""
    results = [
        s for (s, _), row in zip(scored, rows, strict=True) if row["data"]["group"] == "result"
    ]
    alternatives = len(rows) - len(results)
    names = ", ".join(sorted({s.designation for s, _ in scored}))
    adjective = "open " if open_only else ""
    if results:
        best = results[0]
        n = len(results)
        summary = (
            f"Found {n} {adjective}section{'s' if n != 1 else ''} of {names} {where}, ranked by "
            f"your preferences. Best match: {section_label(best)}"
        )
        summary += (
            f", {best.open_seats} open."
            if best.is_open
            else ". It's full right now; you can watch it for an opening."
        )
    else:
        summary = f"No open sections of {names} right now {where}."
    if alternatives:
        summary += f" {alternatives} full section{'s are' if alternatives != 1 else ' is'} listed "
        summary += (
            "separately; watch one to get an alert when a seat opens."
            if source == "fixture"
            else "separately."
        )
    return rows, summary


def _section_row(
    section: Section, scored: Scored, *, term_name: str, source: str, group: str = "result"
) -> dict[str, Any]:
    return {
        "external_id": section.watch_key,
        "label": section_label(section),
        "starts_at": None,
        "ends_at": None,
        "fit": scored.fit,
        "data": {
            "kind": "course_section",
            "source": source,  # "fixture" or "live"
            "group": group,  # "result", or "alternative" (not open, for an open-only request)
            "designation": section.designation,
            "title": section.title,
            "term_code": section.term_code,
            "term_name": term_name,
            "subject_code": section.subject_code,
            "course_id": section.course_id,
            "class_number": section.class_number,
            "package_id": section.package_id,
            "sections": list(section.section_names),
            "meetings": [
                {"days": list(m.days), "start": clock(m.start), "end": clock(m.end)}
                for m in section.meetings
            ],
            "status": section.status,
            "open_seats": section.open_seats,
            "waitlist_total": section.waitlist_total,
            "reasons": scored.reasons,
            "fit_source": scored.fit_source,
            # Watches poll the fixture source; live seat watching isn't built yet.
            "watchable": source == "fixture" and not section.is_open,
            "bookable": False,
        },
    }


async def _start_watch(
    session: AsyncSession, ctx: AppContext, task: TaskRow, courses: list[CourseInfo]
) -> ActionResult:
    if not courses:
        message = _no_course_results(ctx, task.params, courses)
        task = await apply_transition(
            session,
            task,
            to_status=S.FAILED,
            reason=R.NO_RESULTS,
            values={"outcome": {"type": "no_results", "message": message}},
        )
        return ActionResult(task=task, reply=message)
    course = courses[0]
    wanted_section = _wanted_section(task.params)
    packages = ctx.course_source.packages(course.term_code, course.subject_code, course.course_id)
    class_number = None
    title = f"{course.designation} (any section)"
    if wanted_section:
        match = next((p for p in packages if wanted_section in p.section_names), None)
        if match is None:
            # Never widen a named section to the whole course.
            message = _no_course_results(ctx, task.params, courses)
            task = await apply_transition(
                session,
                task,
                to_status=S.FAILED,
                reason=R.NO_RESULTS,
                values={"outcome": {"type": "no_results", "message": message}},
            )
            return ActionResult(task=task, reply=message)
        class_number = match.class_number
        title = f"{course.designation} {' + '.join(match.section_names)}"
    watch, _ = await create_watch(
        session,
        ctx.course_source,
        user_id=task.user_id,
        title=title,
        term_code=course.term_code,
        subject_code=course.subject_code,
        course_id=course.course_id,
        class_number=class_number,
        task_id=task.id,
        interval=ctx.watch_poll_seconds,
    )
    task = await apply_transition(session, task, to_status=S.WATCHING, reason=R.WATCH_STARTED)
    seats = open_seats(
        [p for p in packages if class_number is None or p.class_number == class_number]
    )
    reply = (
        f"Watching {title} for an open seat. I'll alert you once when a seat opens "
        "(saved on the backend, so it survives closing the panel)."
    )
    if seats:
        reply += (
            f" Heads up: {seats} seat{'s are' if seats != 1 else ' is'} open right now, "
            "so I'll alert you the next time it fills and reopens."
        )
    return ActionResult(task=task, reply=reply, watch=watch)


# --- live courses (COURSE_SOURCE=browser) ------------------------------------------------


async def _start_live_course_search(
    session: AsyncSession, task: TaskRow, kind: Kind
) -> ActionResult:
    if kind is Kind.WATCH:
        info = handoff("courses_watch_live")
        task = await apply_transition(
            session,
            task,
            to_status=S.HANDED_OFF,
            reason=R.NOT_BOOKABLE_ONLINE,
            values={"outcome": info},
        )
        return ActionResult(task=task, reply=str(info["message"]), handoff=info)
    params = task.params
    designation = normalize_designation(params.get("course") or "")
    query = designation or (params.get("keywords") or params.get("course") or "").strip()
    code, name = _live_term(params)
    task = await apply_transition(session, task, to_status=S.SEARCHING, reason=R.SEARCH_STARTED)
    problem = None
    if not query:
        problem = "Tell me which course to look for, like CS 354."
    elif code not in SUPPORTED_TERMS:
        problem = unsupported_message(name)
    if problem:
        # ready -> searching -> done/failed: the state machine has no ready -> done edge.
        task = await apply_transition(
            session,
            task,
            to_status=S.DONE if kind is Kind.SEARCH else S.FAILED,
            reason=R.NO_RESULTS,
            values={"outcome": {"type": "no_results", "message": problem}},
        )
        return ActionResult(task=task, reply=problem)
    return ActionResult(
        task=task,
        reply=f"Looking up {query} for {name} in UW's public course search...",
        adapter={
            "site": "enroll_live",
            "op": "search",
            "query": query,
            "designation": designation,
            "term_code": code,
            "term_name": name,
        },
    )


async def course_result(
    session: AsyncSession,
    ctx: AppContext,
    *,
    user_id: str,
    task_id: uuid.UUID,
    version: int,
    outcome: str,
    course: dict[str, Any] | None,
    packages: list[dict[str, Any]],
) -> ActionResult:
    """Rank the packages the extension read from UW's public course search."""
    async with session.begin():
        task = await _load_at(session, user_id, task_id, version, S.SEARCHING)
        if task.module != Module.COURSES or not ctx.live_courses:
            raise IllegalTransition("only live course searches take course results")
        kind = Kind(task.kind)
        if outcome == "error":
            info = {"type": "error", "message": "I couldn't read UW's course search."}
            task = await apply_transition(
                session, task, to_status=S.FAILED, reason=R.INTERNAL_ERROR, values={"outcome": info}
            )
            return ActionResult(task=task, reply=info["message"] + " Please try again.")
        prefs = await ranking_preferences(session, user_id)

    params = task.params
    code, term_name = _live_term(params)
    what = params.get("course") or params.get("keywords") or "that"
    rows: list[dict[str, Any]] = []
    summary = ""
    message = f"I couldn't find {what} in UW's course search for {term_name}."
    if outcome == "found" and course is not None and course["term_code"] != code:
        # Never label another semester's data as the one the user asked for.
        got = SUPPORTED_TERMS.get(course["term_code"], f"term {course['term_code']}")
        message = (
            f"UW's course search returned {course['designation']} for {got}, not {term_name}, "
            "so I'm not showing it. Please try again."
        )
        log.warning("live course result for the wrong term task=%s", task.id)
    elif outcome == "found" and course is not None:
        # Only packages of the course the extension says it found, in the term it searched
        # (which was just checked to be the task's semester).
        sections = [
            s
            for s in parse_live_packages(
                packages, designation=course["designation"], title=course["title"]
            )
            if (s.term_code, s.subject_code, s.course_id)
            == (course["term_code"], course["subject_code"], course["course_id"])
        ]
        rows, summary = await _rank_sections(
            ctx,
            params,
            sections,
            prefs,
            term_name=term_name,
            where=f"for {term_name} (live from UW's public course search)",
            source="live",
        )
        if not rows:
            wanted = _wanted_section(params)
            names = ", ".join(" + ".join(s.section_names) for s in sections)
            message = (
                f"{course['designation']} has no {wanted}. Its sections are: {names}."
                if wanted and sections
                else f"{course['designation']} has no sections listed for {term_name}."
            )

    async with session.begin():
        task = await _reload(session, task)
        if not rows:
            task = await apply_transition(
                session,
                task,
                to_status=S.DONE if kind is Kind.SEARCH else S.FAILED,
                reason=R.NO_RESULTS,
                values={"outcome": {"type": "no_results", "message": message}},
            )
            return ActionResult(task=task, reply=message)
        stored = await _store_candidates(session, task, rows)
        task = await apply_transition(
            session,
            task,
            to_status=S.DONE if kind is Kind.SEARCH else S.CANDIDATES,
            reason=R.RESULTS_READY if kind is Kind.SEARCH else R.CANDIDATES_READY,
        )
        return ActionResult(task=task, reply=summary, candidates=stored)


def _live_term(params: dict[str, Any]) -> tuple[str, str]:
    """(code, name) to search: the semester stored on the task, else today's term."""
    return parse_term(params.get("term")) or resolve_term(None, datetime.now(CENTRAL).date())


# --- CBTF adapter results ----------------------------------------------------------------


async def adapter_result(
    session: AsyncSession,
    ctx: AppContext,
    *,
    user_id: str,
    task_id: uuid.UUID,
    version: int,
    page_state: str,
    candidates: list[dict[str, Any]],
) -> ActionResult:
    async with session.begin():
        task = await _load_at(session, user_id, task_id, version, S.SEARCHING)
        if task.module != Module.CBTF:
            raise IllegalTransition("only CBTF tasks take adapter results")
        if page_state == "login_required":
            task = await apply_transition(
                session, task, to_status=S.AWAITING_LOGIN, reason=R.LOGIN_REQUIRED
            )
            return ActionResult(
                task=task,
                reply=(
                    "Please sign in on the exam-scheduling tab with your NetID and Duo, then "
                    "press Continue. Never type your password into Jev."
                ),
            )
        if page_state != "expected_page":
            info = {"type": "error", "message": "The exam page didn't look like I expected."}
            task = await apply_transition(
                session,
                task,
                to_status=S.FAILED,
                reason=R.INTERNAL_ERROR,
                values={"outcome": info},
            )
            return ActionResult(task=task, reply=info["message"] + " Nothing was booked.")
        prefs = await ranking_preferences(session, user_id)

    matching = _filter_slots(task.params, candidates)
    scored = [
        (
            c,
            score_slot(
                c["starts_at"],
                c.get("seats_left"),
                task.params,
                prefs,
                local_start=c["starts_at"].astimezone(CENTRAL).time(),
            ),
        )
        for c in matching
    ]
    scored.sort(key=lambda p: (-p[1].fit, p[0]["starts_at"]))
    await blend_jev_fit(
        ctx.decider,
        enabled=ctx.jev_enabled,
        state={"request": task.params, "preferences": prefs.__dict__},
        items=[(f"{c['label']} at {c.get('location')}", sc) for c, sc in scored],
    )
    scored.sort(key=lambda p: (-p[1].fit, p[0]["starts_at"]))

    async with session.begin():
        task = await _reload(session, task)
        if not scored:
            message = "No open sessions on the exam page match the course and times you gave."
            to = S.DONE if task.kind == Kind.SEARCH else S.FAILED
            task = await apply_transition(
                session,
                task,
                to_status=to,
                reason=R.NO_RESULTS,
                values={"outcome": {"type": "no_results", "message": message}},
            )
            return ActionResult(task=task, reply=message)
        rows = [_slot_row(c, sc, bookable=task.kind == Kind.BOOK) for c, sc in scored]
        stored = await _store_candidates(session, task, rows)
        if task.kind == Kind.SEARCH:
            task = await apply_transition(session, task, to_status=S.DONE, reason=R.RESULTS_READY)
            reply = f"Found {len(stored)} matching session(s). Best: {stored[0].label}."
        else:
            task = await apply_transition(
                session, task, to_status=S.CANDIDATES, reason=R.CANDIDATES_READY
            )
            reply = (
                f"Found {len(stored)} matching session(s), ranked by your preferences. Pick one; "
                "nothing is booked until you confirm."
            )
        return ActionResult(task=task, reply=reply, candidates=stored)


def _filter_slots(params: dict[str, Any], candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    course = normalize_designation(params.get("course") or "")
    exam = (params.get("exam") or "").lower().strip()
    earliest = _dt(params.get("earliest"))
    latest = _dt(params.get("latest"))
    out = []
    for c in candidates:
        if normalize_designation(c["course"]) != course:
            continue
        if exam and exam not in ("exam",) and exam not in (c.get("exam") or "").lower():
            continue
        if c.get("seats_left") == 0:
            continue
        if earliest and c["starts_at"] < earliest:
            continue
        if latest and c["starts_at"] > latest:
            continue
        out.append(c)
    return out


def _dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _slot_row(c: dict[str, Any], scored: Scored, *, bookable: bool) -> dict[str, Any]:
    return {
        "external_id": c["external_id"],
        "label": c["label"],
        "starts_at": c["starts_at"],
        "ends_at": c.get("ends_at"),
        "fit": scored.fit,
        "data": {
            "kind": "cbtf_slot",
            "source": "prairietest_fixture",
            "slot_id": c["external_id"],
            "course": c["course"],
            "exam": c.get("exam"),
            "location": c.get("location"),
            "seats_left": c.get("seats_left"),
            "reasons": scored.reasons,
            "fit_source": scored.fit_source,
            "bookable": bookable,
            "watchable": False,
        },
    }


async def resume_after_login(
    session: AsyncSession, *, user_id: str, task_id: uuid.UUID, version: int
) -> ActionResult:
    async with session.begin():
        task = await _load_at(session, user_id, task_id, version, S.AWAITING_LOGIN)
        task = await apply_transition(
            session, task, to_status=S.SEARCHING, reason=R.LOGIN_COMPLETED
        )
        return ActionResult(
            task=task, reply="Thanks. Checking the exam page again...", adapter=_adapter("search")
        )


# --- select / confirm / commit / verify ------------------------------------------------------


async def _candidate(session: AsyncSession, task: TaskRow, candidate_id: uuid.UUID) -> CandidateRow:
    result = await session.execute(
        select(CandidateRow).where(
            CandidateRow.id == candidate_id,
            CandidateRow.task_id == task.id,
            CandidateRow.user_id == task.user_id,
        )
    )
    candidate = result.scalar_one_or_none()
    if candidate is None:
        raise CandidateNotFound(f"candidate {candidate_id} not on task {task.id}")
    return candidate


async def select_candidate(
    session: AsyncSession,
    *,
    user_id: str,
    task_id: uuid.UUID,
    version: int,
    candidate_id: uuid.UUID,
) -> ActionResult:
    async with session.begin():
        task = await _load_at(session, user_id, task_id, version, S.CANDIDATES)
        candidate = await _candidate(session, task, candidate_id)
        if task.module == Module.COURSES:
            info = handoff("courses_enroll", class_number=candidate.data["class_number"])
            task = await apply_transition(
                session,
                task,
                to_status=S.HANDED_OFF,
                reason=R.NOT_BOOKABLE_ONLINE,
                values={"outcome": info, "selected_candidate_id": candidate.id},
            )
            return ActionResult(task=task, reply=str(info["message"]), handoff=info)
        task = await apply_transition(
            session,
            task,
            to_status=S.AWAITING_CONFIRM,
            reason=R.CANDIDATE_SELECTED,
            values={"selected_candidate_id": candidate.id},
        )
        return ActionResult(
            task=task,
            reply=f"Confirm to reserve {candidate.label}. Nothing is booked until you confirm.",
            candidates=[candidate],
        )


async def _revoke_tokens(session: AsyncSession, task_id: uuid.UUID) -> None:
    await session.execute(
        update(ConfirmTokenRow)
        .where(
            ConfirmTokenRow.task_id == task_id,
            ConfirmTokenRow.used_at.is_(None),
            ConfirmTokenRow.revoked_at.is_(None),
        )
        .values(revoked_at=utcnow())
    )


async def unselect(
    session: AsyncSession, *, user_id: str, task_id: uuid.UUID, version: int
) -> ActionResult:
    async with session.begin():
        task = await _load_at(session, user_id, task_id, version, S.AWAITING_CONFIRM)
        await _revoke_tokens(session, task.id)
        task = await apply_transition(
            session,
            task,
            to_status=S.CANDIDATES,
            reason=R.CANDIDATE_CHANGED,
            values={"selected_candidate_id": None},
        )
        return ActionResult(
            task=task,
            reply="No problem. Pick another option.",
            candidates=await list_candidates(session, task),
        )


async def issue_confirm_token(
    session: AsyncSession,
    ctx: AppContext,
    *,
    user_id: str,
    task_id: uuid.UUID,
    version: int,
    candidate_id: uuid.UUID,
) -> tuple[str, datetime]:
    """The user pressed Confirm for this exact candidate. Earlier unused tokens are revoked."""
    async with session.begin():
        task = await _load_at(session, user_id, task_id, version, S.AWAITING_CONFIRM)
        if task.selected_candidate_id != candidate_id:
            raise ConfirmationRequired("confirm the option you selected")
        await _candidate(session, task, candidate_id)
        await _revoke_tokens(session, task.id)
        token = secrets.token_urlsafe(32)
        now = utcnow()
        expires = now + timedelta(seconds=ctx.confirm_ttl_seconds)
        session.add(
            ConfirmTokenRow(
                token_hash=_hash(token),
                user_id=user_id,
                task_id=task.id,
                candidate_id=candidate_id,
                created_at=now,
                expires_at=expires,
            )
        )
        await session.flush()
        return token, expires


async def commit(
    session: AsyncSession,
    *,
    user_id: str,
    task_id: uuid.UUID,
    candidate_id: uuid.UUID,
    token: str,
) -> ActionResult:
    """Consume the token and move awaiting_confirm -> executing, atomically.

    Every failure is the same ConfirmationRequired (403) so a caller can't probe which part of
    the binding was wrong. A failed attempt changes nothing.
    """
    async with session.begin():
        task = await load_task(session, user_id=user_id, task_id=task_id)
        if task.status != S.AWAITING_CONFIRM or task.selected_candidate_id != candidate_id:
            raise ConfirmationRequired("no confirmed selection for this candidate")
        now = utcnow()
        consumed = await session.execute(
            update(ConfirmTokenRow)
            .where(
                ConfirmTokenRow.token_hash == _hash(token),
                ConfirmTokenRow.user_id == user_id,
                ConfirmTokenRow.task_id == task.id,
                ConfirmTokenRow.candidate_id == candidate_id,
                ConfirmTokenRow.used_at.is_(None),
                ConfirmTokenRow.revoked_at.is_(None),
                ConfirmTokenRow.expires_at > now,
            )
            .values(used_at=now)
        )
        if consumed.rowcount != 1:
            raise ConfirmationRequired("confirm token is invalid, used, expired or not for this")
        task = await apply_authorized_transition(
            session, task, to_status=S.EXECUTING, reason=R.COMMIT_AUTHORIZED
        )
        candidate = await _candidate(session, task, candidate_id)
        return ActionResult(
            task=task, reply=f"Reserving {candidate.label}...", candidates=[candidate]
        )


async def booking_result(
    session: AsyncSession,
    ctx: AppContext,
    *,
    user_id: str,
    task_id: uuid.UUID,
    candidate_id: uuid.UUID,
    outcome: str,
    confirmation: dict[str, Any] | None,
    page_text: str,
) -> ActionResult:
    async with session.begin():
        task = await load_task(session, user_id=user_id, task_id=task_id)
        if task.status != S.EXECUTING or task.selected_candidate_id != candidate_id:
            raise IllegalTransition("no booking in progress for this candidate")
        candidate = await _candidate(session, task, candidate_id)

    matches = outcome == "confirmed" and _confirmation_matches(candidate, confirmation)
    jev_disagrees = False
    if matches and ctx.jev_enabled and page_text:
        jev_disagrees = await _jev_says_failed(ctx, page_text)

    async with session.begin():
        task = await _reload(session, task)
        if outcome != "confirmed":
            info = {
                "type": "error",
                "message": (
                    "I couldn't confirm the reservation went through. Check the exam page "
                    "before trying again."
                ),
            }
            task = await apply_transition(
                session,
                task,
                to_status=S.FAILED,
                reason=R.BOOKING_FAILED,
                values={"outcome": info},
            )
            return ActionResult(task=task, reply=info["message"])
        if not matches or jev_disagrees:
            info = {
                "type": "handoff",
                "reason": "verification_failed",
                "message": (
                    "The page reported a reservation, but I couldn't verify it matches the "
                    f"session you confirmed ({candidate.label}). Check your reservations on the "
                    "exam page directly."
                ),
                "url": None,
                "phone": None,
            }
            reason = R.VERIFICATION_FAILED if not matches else R.OUTCOME_UNKNOWN
            task = await apply_transition(
                session, task, to_status=S.HANDED_OFF, reason=reason, values={"outcome": info}
            )
            return ActionResult(task=task, reply=info["message"], handoff=info)

        assert confirmation is not None
        title = " ".join(
            x for x in (candidate.data.get("course"), candidate.data.get("exam"), "(CBTF)") if x
        )
        reservation = ReservationRow(
            id=uuid.uuid4(),
            task_id=task.id,
            user_id=user_id,
            candidate_id=candidate.id,
            module=task.module,
            title=title,
            location=confirmation.get("location"),
            confirmation_code=confirmation["confirmation_code"],
            starts_at=confirmation["starts_at"],
            ends_at=confirmation.get("ends_at"),
            created_at=utcnow(),
        )
        session.add(reservation)
        await session.flush()
        info = {
            "type": "reservation",
            "reservation_id": str(reservation.id),
            "title": title,
            "label": candidate.label,
            "location": reservation.location,
            "confirmation_code": reservation.confirmation_code,
            "verified": True,
            "fixture": True,
        }
        task = await apply_transition(
            session, task, to_status=S.DONE, reason=R.BOOKING_SUCCEEDED, values={"outcome": info}
        )
        return ActionResult(
            task=task,
            reply=(
                f"Reserved and verified: {title}, {candidate.label}. Confirmation "
                f"{reservation.confirmation_code}. This was the saved local fixture page, not "
                "a real reservation."
            ),
            reservation=reservation,
        )


def _confirmation_matches(candidate: CandidateRow, confirmation: dict[str, Any] | None) -> bool:
    if not confirmation or candidate.starts_at is None:
        return False
    if normalize_designation(confirmation["course"]) != normalize_designation(
        candidate.data.get("course", "")
    ):
        return False
    if confirmation["starts_at"] != candidate.starts_at:
        return False
    exam = candidate.data.get("exam")
    return not exam or (confirmation.get("exam") or "").lower() == exam.lower()


async def _jev_says_failed(ctx: AppContext, page_text: str) -> bool:
    try:
        decisions = await asyncio.to_thread(
            ctx.decider, page_text[:4000], {"success": get_question("success")}
        )
        decision = decisions["success"]
    except Exception as exc:  # noqa: BLE001 - advisory only; code verification already passed
        log.warning("success decision failed: %s", type(exc).__name__)
        return False
    return (
        decision.source == "jev"
        and decision.answer is False
        and passes_threshold("success", decision.confidence)
    )


async def get_reservation(
    session: AsyncSession, *, user_id: str, task_id: uuid.UUID
) -> ReservationRow:
    result = await session.execute(
        select(ReservationRow).where(
            ReservationRow.task_id == task_id, ReservationRow.user_id == user_id
        )
    )
    reservation = result.scalar_one_or_none()
    if reservation is None:
        raise CandidateNotFound(f"no reservation for task {task_id}")
    return reservation
