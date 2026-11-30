"""Persistent course seat watches and deduplicated seat-open alerts.

A watch targets one enrollment package (class_number) or any package of a course (null).
Each check reads the course source and compares open seats with the last check:

    last_open_seats == 0 (or unknown-but-closed) and now > 0  -> an opening
    an opening: open_seq += 1, status -> triggered, one alert with (watch_id, open_seq)

Dedupe is enforced twice: the conditional UPDATE only succeeds for the check that saw the
watch at its old open_seq, and alerts has UNIQUE (watch_id, open_seq). Repeated checks while
seats stay open, a second worker, or a retry can never write a second alert for one opening.
Resuming a triggered watch keeps last_open_seats, so it alerts again only after the section
closes and reopens.

Polling is polite: per-watch next_check_at with jitter, and exponential backoff on errors.
"""

from __future__ import annotations

import asyncio
import logging
import random
import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.courses.packages import Section
from app.courses.source import CourseSourceError, FixtureCourseSource
from app.db.models import AlertRow, CandidateRow, TaskRow, WatchRow
from app.db.types import utcnow
from app.domain.errors import WatchNotFound
from app.domain.tasks import ReasonCode, TaskStatus
from app.services.tasks import apply_transition

log = logging.getLogger(__name__)

ENROLL_URL = "https://enroll.wisc.edu/"
MAX_BACKOFF_EXPONENT = 5


def _relevant(sections: list[Section], class_number: int | None) -> list[Section]:
    return [s for s in sections if class_number is None or s.class_number == class_number]


def open_seats(sections: list[Section]) -> int:
    return sum(s.open_seats for s in sections if s.is_open)


def _next_check(now: datetime, interval: int, errors: int = 0) -> datetime:
    base = interval * (2 ** min(errors, MAX_BACKOFF_EXPONENT))
    return now + timedelta(seconds=base + random.uniform(0, interval * 0.2))


async def _existing(
    session: AsyncSession, user_id: str, term: str, subject: str, course: str, cls: int | None
) -> WatchRow | None:
    result = await session.execute(
        select(WatchRow).where(
            WatchRow.user_id == user_id,
            WatchRow.term_code == term,
            WatchRow.subject_code == subject,
            WatchRow.course_id == course,
            WatchRow.class_number.is_(None) if cls is None else WatchRow.class_number == cls,
        )
    )
    return result.scalars().first()


async def create_watch(
    session: AsyncSession,
    source: FixtureCourseSource,
    *,
    user_id: str,
    title: str,
    term_code: str,
    subject_code: str,
    course_id: str,
    class_number: int | None,
    task_id: uuid.UUID | None = None,
    interval: int = 60,
) -> tuple[WatchRow, bool]:
    """(watch, created). Watching the same target twice returns the existing watch."""
    existing = await _existing(session, user_id, term_code, subject_code, course_id, class_number)
    if existing is not None:
        return existing, False
    now = utcnow()
    seats = open_seats(_relevant(source.packages(term_code, subject_code, course_id), class_number))
    watch = WatchRow(
        id=uuid.uuid4(),
        user_id=user_id,
        task_id=task_id,
        module="courses",
        title=title,
        term_code=term_code,
        subject_code=subject_code,
        course_id=course_id,
        class_number=class_number,
        status="active",
        last_open_seats=seats,
        open_seq=0,
        last_checked_at=now,
        next_check_at=_next_check(now, interval),
        consecutive_errors=0,
        created_at=now,
        updated_at=now,
    )
    session.add(watch)
    await session.flush()
    return watch, True


async def create_watch_from_candidate(
    session: AsyncSession,
    source: FixtureCourseSource,
    *,
    user_id: str,
    candidate_id: uuid.UUID,
    interval: int = 60,
) -> tuple[WatchRow, bool]:
    result = await session.execute(
        select(CandidateRow).where(CandidateRow.id == candidate_id, CandidateRow.user_id == user_id)
    )
    candidate = result.scalar_one_or_none()
    if candidate is None or candidate.data.get("kind") != "course_section":
        raise WatchNotFound("candidate is not a watchable course section")
    d = candidate.data
    return await create_watch(
        session,
        source,
        user_id=user_id,
        title=f"{d['designation']} {' + '.join(d['sections'])}",
        term_code=d["term_code"],
        subject_code=d["subject_code"],
        course_id=d["course_id"],
        class_number=int(d["class_number"]),
        interval=interval,
    )


async def list_watches(session: AsyncSession, user_id: str) -> list[WatchRow]:
    result = await session.execute(
        select(WatchRow).where(WatchRow.user_id == user_id).order_by(WatchRow.created_at.desc())
    )
    return list(result.scalars())


async def load_watch(session: AsyncSession, user_id: str, watch_id: uuid.UUID) -> WatchRow:
    result = await session.execute(
        select(WatchRow).where(WatchRow.id == watch_id, WatchRow.user_id == user_id)
    )
    watch = result.scalar_one_or_none()
    if watch is None:
        raise WatchNotFound(f"watch {watch_id} not found")
    return watch


async def set_active(
    session: AsyncSession, user_id: str, watch_id: uuid.UUID, active: bool, *, interval: int = 60
) -> WatchRow:
    watch = await load_watch(session, user_id, watch_id)
    now = utcnow()
    watch.status = "active" if active else "paused"
    watch.updated_at = now
    if active:
        watch.next_check_at = now  # check soon after resuming
        watch.consecutive_errors = 0
    await session.flush()
    return watch


async def delete_watch(session: AsyncSession, user_id: str, watch_id: uuid.UUID) -> None:
    watch = await load_watch(session, user_id, watch_id)
    await session.execute(delete(AlertRow).where(AlertRow.watch_id == watch.id))
    await session.execute(delete(WatchRow).where(WatchRow.id == watch.id))


async def check_watch(
    session: AsyncSession,
    source: FixtureCourseSource,
    watch: WatchRow,
    *,
    interval: int = 60,
    now: datetime | None = None,
) -> AlertRow | None:
    """One check. Returns the new alert when this check observed an opening, else None.

    The caller owns the transaction. Paused or triggered watches are not checked.
    """
    if watch.status != "active":
        return None
    now = now or utcnow()
    try:
        sections = _relevant(
            source.packages(watch.term_code, watch.subject_code, watch.course_id),
            watch.class_number,
        )
    except CourseSourceError as exc:
        errors = watch.consecutive_errors + 1
        await session.execute(
            update(WatchRow)
            .where(WatchRow.id == watch.id)
            .values(
                consecutive_errors=errors,
                last_checked_at=now,
                next_check_at=_next_check(now, interval, errors),
                updated_at=now,
            )
        )
        log.warning("watch check failed watch=%s error=%s", watch.id, type(exc).__name__)
        return None

    seats = open_seats(sections)
    was_closed = not watch.last_open_seats
    common = {
        "last_open_seats": seats,
        "last_checked_at": now,
        "consecutive_errors": 0,
        "next_check_at": _next_check(now, interval),
        "updated_at": now,
    }
    if not (was_closed and seats > 0):
        await session.execute(update(WatchRow).where(WatchRow.id == watch.id).values(**common))
        return None

    old_seq = watch.open_seq
    claimed = await session.execute(
        update(WatchRow)
        .where(WatchRow.id == watch.id, WatchRow.open_seq == old_seq, WatchRow.status == "active")
        .values(open_seq=old_seq + 1, status="triggered", **common)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        return None  # another check already recorded this opening
    open_names = ", ".join(" + ".join(s.section_names) for s in sections if s.is_open)
    alert = AlertRow(
        id=uuid.uuid4(),
        user_id=watch.user_id,
        watch_id=watch.id,
        open_seq=old_seq + 1,
        title=f"Seat open: {watch.title}",
        message=(
            f"{seats} seat{'s' if seats != 1 else ''} open in {open_names}. "
            "Enroll yourself in Course Search & Enroll; Jev doesn't enroll for you."
        )[:500],
        url=ENROLL_URL,
        created_at=now,
    )
    try:
        async with session.begin_nested():
            session.add(alert)
            await session.flush()
    except IntegrityError:
        return None  # UNIQUE (watch_id, open_seq): already alerted for this opening
    if watch.task_id is not None:
        task = await session.get(TaskRow, watch.task_id)
        if task is not None and task.status == TaskStatus.WATCHING:
            await apply_transition(
                session, task, to_status=TaskStatus.DONE, reason=ReasonCode.SEAT_OPENED
            )
    await session.refresh(watch)
    log.info("seat opened watch=%s seq=%s", watch.id, old_seq + 1)
    return alert


async def check_due_watches(
    sessionmaker: async_sessionmaker[AsyncSession],
    source: FixtureCourseSource,
    *,
    interval: int = 60,
    now: datetime | None = None,
    limit: int = 100,
) -> int:
    """Check every active watch whose next_check_at has passed. Returns alerts created."""
    now = now or utcnow()
    async with sessionmaker() as session:
        result = await session.execute(
            select(WatchRow.id, WatchRow.user_id)
            .where(WatchRow.status == "active", WatchRow.next_check_at <= now)
            .order_by(WatchRow.next_check_at)
            .limit(limit)
        )
        due = list(result.all())
    created = 0
    for watch_id, user_id in due:
        async with sessionmaker() as session, session.begin():
            watch = await session.get(WatchRow, watch_id)
            if watch is None:
                continue
            if await check_watch(session, source, watch, interval=interval, now=now):
                created += 1
    return created


async def run_watcher(sessionmaker, source, *, interval: int) -> None:
    """Background loop started by the app lifespan when WATCHER_ENABLED."""
    tick = min(15, interval)
    while True:
        try:
            await check_due_watches(sessionmaker, source, interval=interval)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one bad pass must not stop the loop
            log.warning("watcher pass failed: %s", type(exc).__name__)
        await asyncio.sleep(tick)


async def list_alerts(
    session: AsyncSession, user_id: str, *, pending_only: bool = False, limit: int = 50
) -> list[AlertRow]:
    query = select(AlertRow).where(AlertRow.user_id == user_id)
    if pending_only:
        query = query.where(AlertRow.delivered_at.is_(None))
    result = await session.execute(query.order_by(AlertRow.created_at.desc()).limit(limit))
    return list(result.scalars())


async def ack_alert(session: AsyncSession, user_id: str, alert_id: uuid.UUID) -> AlertRow:
    result = await session.execute(
        select(AlertRow).where(AlertRow.id == alert_id, AlertRow.user_id == user_id)
    )
    alert = result.scalar_one_or_none()
    if alert is None:
        raise WatchNotFound(f"alert {alert_id} not found")
    if alert.delivered_at is None:
        alert.delivered_at = utcnow()
        await session.flush()
    return alert
