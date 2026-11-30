"""Watches, alerts and preferences for the current user."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Response, status

from app.api.common import CtxDep, SessionDep, UserDep
from app.schemas.actions import AlertOut, PreferencesIO, WatchCreateIn, WatchOut, WatchPatchIn
from app.services.preferences import get_preferences, put_preferences
from app.watchers import seats

router = APIRouter(tags=["watches"])


@router.get("/watches", response_model=list[WatchOut])
async def list_watches(user: UserDep, session: SessionDep):
    return [WatchOut.model_validate(w) for w in await seats.list_watches(session, user.id)]


@router.post("/watches", response_model=WatchOut)
async def create_watch(
    body: WatchCreateIn, user: UserDep, session: SessionDep, ctx: CtxDep, response: Response
):
    async with session.begin():
        watch, created = await seats.create_watch_from_candidate(
            session,
            ctx.course_source,
            user_id=user.id,
            candidate_id=body.candidate_id,
            interval=ctx.watch_poll_seconds,
        )
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return WatchOut.model_validate(watch)


@router.patch("/watches/{watch_id}", response_model=WatchOut)
async def patch_watch(
    watch_id: UUID, body: WatchPatchIn, user: UserDep, session: SessionDep, ctx: CtxDep
):
    async with session.begin():
        watch = await seats.set_active(
            session, user.id, watch_id, body.active, interval=ctx.watch_poll_seconds
        )
    return WatchOut.model_validate(watch)


@router.delete("/watches/{watch_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_watch(watch_id: UUID, user: UserDep, session: SessionDep):
    async with session.begin():
        await seats.delete_watch(session, user.id, watch_id)


@router.post("/watches/{watch_id}/check", response_model=WatchOut)
async def check_now(watch_id: UUID, user: UserDep, session: SessionDep, ctx: CtxDep):
    """Check one watch immediately (the background loop does this on its own schedule)."""
    async with session.begin():
        watch = await seats.load_watch(session, user.id, watch_id)
        await seats.check_watch(session, ctx.course_source, watch, interval=ctx.watch_poll_seconds)
        await session.refresh(watch)
    return WatchOut.model_validate(watch)


@router.get("/alerts", response_model=list[AlertOut])
async def list_alerts(user: UserDep, session: SessionDep, pending: bool = False):
    rows = await seats.list_alerts(session, user.id, pending_only=pending)
    return [AlertOut.model_validate(a) for a in rows]


@router.post("/alerts/{alert_id}/ack", response_model=AlertOut)
async def ack_alert(alert_id: UUID, user: UserDep, session: SessionDep):
    async with session.begin():
        alert = await seats.ack_alert(session, user.id, alert_id)
    return AlertOut.model_validate(alert)


@router.get("/preferences", response_model=PreferencesIO)
async def read_preferences(user: UserDep, session: SessionDep):
    return PreferencesIO(**await get_preferences(session, user.id))


@router.put("/preferences", response_model=PreferencesIO)
async def write_preferences(body: PreferencesIO, user: UserDep, session: SessionDep):
    async with session.begin():
        # Partial update: fields the client didn't send keep their saved values.
        values = body.model_dump(exclude_unset=True)
        return PreferencesIO(**await put_preferences(session, user.id, values))
