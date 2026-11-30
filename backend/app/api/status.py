"""GET /status: which modes this backend runs in, for the side panel header.

Requires identity, so the panel can also use it to check a bearer token. Never shows keys.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.agent.offline import OfflineLLM
from app.api.common import UserDep
from app.schemas.actions import StatusOut

router = APIRouter(tags=["health"])


@router.get("/status", response_model=StatusOut)
async def get_status(request: Request, user: UserDep) -> StatusOut:
    state = request.app.state
    return StatusOut(
        user=user.id,
        extraction="offline_rules" if isinstance(state.llm_client, OfflineLLM) else "anthropic",
        decisions="jev" if state.ctx.jev_enabled else "offline_rules",
        course_source="browser" if state.ctx.live_courses else state.ctx.course_source.name,
        fixtures=state.ctx.fixtures_enabled,
        watcher=state.settings.watcher_enabled,
    )
