"""Task actions: POST /tasks/{id}/run, /adapter-result, /resume, /select, /unselect,
/confirm, /commit, /booking-result; GET /tasks/{id}/candidates and /reservation.ics.

Errors: 404 not this user's task/candidate, 409 wrong status or stale version, 403 a commit
without a valid confirm token (see app.services.actions.commit).
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import Response

from app.api.common import CtxDep, SessionDep, UserDep
from app.calendar.ics import reservation_ics
from app.schemas.actions import (
    ActionResponse,
    AdapterResultIn,
    BookingResultIn,
    CandidateOut,
    CommitIn,
    ConfirmIn,
    ConfirmOut,
    CourseResultIn,
    ReservationOut,
    SelectIn,
    VersionIn,
    WatchOut,
)
from app.schemas.tasks import TaskOut
from app.services import actions
from app.services.tasks import load_task

router = APIRouter(prefix="/tasks/{task_id}", tags=["actions"])


def to_response(result: actions.ActionResult) -> ActionResponse:
    reservation = None
    if result.reservation is not None:
        r = result.reservation
        reservation = ReservationOut(
            id=r.id,
            task_id=r.task_id,
            title=r.title,
            location=r.location,
            confirmation_code=r.confirmation_code,
            starts_at=r.starts_at,
            ends_at=r.ends_at,
            ics_path=f"/tasks/{r.task_id}/reservation.ics",
        )
    return ActionResponse(
        task=TaskOut.model_validate(result.task),
        reply=result.reply,
        candidates=[CandidateOut.model_validate(c) for c in result.candidates],
        handoff=result.handoff,
        adapter=result.adapter,
        watch=WatchOut.model_validate(result.watch) if result.watch is not None else None,
        reservation=reservation,
    )


@router.post("/run", response_model=ActionResponse)
async def run(task_id: UUID, body: VersionIn, user: UserDep, session: SessionDep, ctx: CtxDep):
    return to_response(
        await actions.run(
            session, ctx, user_id=user.id, task_id=task_id, version=body.expected_version
        )
    )


@router.post("/adapter-result", response_model=ActionResponse)
async def adapter_result(
    task_id: UUID, body: AdapterResultIn, user: UserDep, session: SessionDep, ctx: CtxDep
):
    return to_response(
        await actions.adapter_result(
            session,
            ctx,
            user_id=user.id,
            task_id=task_id,
            version=body.expected_version,
            page_state=body.page_state,
            candidates=[c.model_dump() for c in body.candidates],
        )
    )


@router.post("/course-result", response_model=ActionResponse)
async def course_result(
    task_id: UUID, body: CourseResultIn, user: UserDep, session: SessionDep, ctx: CtxDep
):
    """Live courses: the extension posts what it read from UW's public course search."""
    return to_response(
        await actions.course_result(
            session,
            ctx,
            user_id=user.id,
            task_id=task_id,
            version=body.expected_version,
            outcome=body.outcome,
            course=body.course.model_dump() if body.course else None,
            packages=[p.model_dump(by_alias=True) for p in body.packages],
        )
    )


@router.post("/resume", response_model=ActionResponse)
async def resume(task_id: UUID, body: VersionIn, user: UserDep, session: SessionDep):
    return to_response(
        await actions.resume_after_login(
            session, user_id=user.id, task_id=task_id, version=body.expected_version
        )
    )


@router.post("/select", response_model=ActionResponse)
async def select(task_id: UUID, body: SelectIn, user: UserDep, session: SessionDep):
    return to_response(
        await actions.select_candidate(
            session,
            user_id=user.id,
            task_id=task_id,
            version=body.expected_version,
            candidate_id=body.candidate_id,
        )
    )


@router.post("/unselect", response_model=ActionResponse)
async def unselect(task_id: UUID, body: VersionIn, user: UserDep, session: SessionDep):
    return to_response(
        await actions.unselect(
            session, user_id=user.id, task_id=task_id, version=body.expected_version
        )
    )


@router.post("/confirm", response_model=ConfirmOut)
async def confirm(task_id: UUID, body: ConfirmIn, user: UserDep, session: SessionDep, ctx: CtxDep):
    token, expires = await actions.issue_confirm_token(
        session,
        ctx,
        user_id=user.id,
        task_id=task_id,
        version=body.expected_version,
        candidate_id=body.candidate_id,
    )
    return ConfirmOut(confirm_token=token, expires_at=expires, candidate_id=body.candidate_id)


@router.post("/commit", response_model=ActionResponse)
async def commit(task_id: UUID, body: CommitIn, user: UserDep, session: SessionDep):
    return to_response(
        await actions.commit(
            session,
            user_id=user.id,
            task_id=task_id,
            candidate_id=body.candidate_id,
            token=body.confirm_token,
        )
    )


@router.post("/booking-result", response_model=ActionResponse)
async def booking_result(
    task_id: UUID, body: BookingResultIn, user: UserDep, session: SessionDep, ctx: CtxDep
):
    return to_response(
        await actions.booking_result(
            session,
            ctx,
            user_id=user.id,
            task_id=task_id,
            candidate_id=body.candidate_id,
            outcome=body.outcome,
            confirmation=body.confirmation.model_dump() if body.confirmation else None,
            page_text=body.page_text,
        )
    )


@router.get("/candidates", response_model=list[CandidateOut])
async def get_candidates(task_id: UUID, user: UserDep, session: SessionDep):
    task = await load_task(session, user_id=user.id, task_id=task_id)
    return [CandidateOut.model_validate(c) for c in await actions.list_candidates(session, task)]


@router.get("/reservation.ics")
async def reservation_calendar(task_id: UUID, user: UserDep, session: SessionDep):
    reservation = await actions.get_reservation(session, user_id=user.id, task_id=task_id)
    return Response(
        reservation_ics(reservation),
        media_type="text/calendar",
        headers={"Content-Disposition": 'attachment; filename="reservation.ics"'},
    )
