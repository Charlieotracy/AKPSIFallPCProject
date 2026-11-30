"""POST /chat: one chat message in, a reply and (usually) a task out.

New message (no task_id):
    route, extract and check readiness, then create the task in needs_info or ready.
Follow-up answer (task_id + expected_version):
    the task must be this user's and in needs_info; its params are updated, and it moves
    to ready once nothing required is missing.

Conversation outcomes are 200s; `outcome` says which one. Only request problems are errors:
404 unknown or another user's task, 409 task not in needs_info or a stale version, 503 no
LLM client (never in practice: without ANTHROPIC_API_KEY the app uses offline rules) or Claude
unreachable. The message text is never stored or logged; only
schema-shaped params are.
"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

import anthropic
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.orchestrator import ChatTurn, Pending, handle_message, replies
from app.agent.orchestrator.chat import Decider
from app.agent.orchestrator.schemas import CoursesParams
from app.api.deps import CurrentUser, get_current_user
from app.courses.terms import SUPPORTED_TERMS, parse_term
from app.db.session import get_session
from app.domain.errors import IllegalTransition, InvalidTaskParams, TaskNotFound, VersionConflict
from app.domain.tasks import Kind, Module, TaskStatus
from app.schemas.tasks import TaskOut
from app.services.preferences import get_preferences
from app.services.tasks import create_task, load_task, provide_info

router = APIRouter(tags=["chat"])

MAX_MESSAGE_CHARS = 2000


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    # Set when the side panel already knows the module (quick action, or the user picked one
    # after a clarify_module reply). Skips Jev `route`.
    module: Module | None = None
    # Set when the message answers a follow-up question on this needs_info task.
    task_id: UUID | None = None
    expected_version: int | None = Field(default=None, ge=1)
    # The side panel's semester selector. Used for course tasks only, and only when the message
    # doesn't name a semester itself (the message wins). Unset: the saved preference, if any.
    course_term: Literal["1272", "1274"] | None = None

    @model_validator(mode="after")
    def _follow_up_fields(self) -> ChatRequest:
        if (self.task_id is None) != (self.expected_version is None):
            raise ValueError("task_id and expected_version go together")
        if self.task_id is not None and self.module is not None:
            raise ValueError("a follow-up uses the task's module; don't send module")
        return self


class ChatResponse(BaseModel):
    outcome: Literal["task", "clarify_module", "out_of_scope", "rephrase"]
    reply: str
    task: TaskOut | None = None
    missing: list[str] = Field(default_factory=list)
    choices: list[Module] = Field(default_factory=list)


def get_llm_client(request: Request) -> anthropic.AsyncAnthropic:
    client = getattr(request.app.state, "llm_client", None)
    if client is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="chat is not configured",
        )
    return client


def get_decider(request: Request) -> Decider:
    return request.app.state.decider


UserDep = Annotated[CurrentUser, Depends(get_current_user)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
LlmDep = Annotated[anthropic.AsyncAnthropic, Depends(get_llm_client)]
DeciderDep = Annotated[Decider, Depends(get_decider)]


@router.post("/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest, user: UserDep, session: SessionDep, llm: LlmDep, decider: DeciderDep
) -> ChatResponse:
    if body.task_id is not None:
        return await _follow_up(body, user, session, llm, decider)

    try:
        turn = await handle_message(
            body.message,
            llm=llm,
            decider=decider,
            module=body.module.value if body.module else None,
        )
    except anthropic.APIError:
        raise _assistant_unavailable() from None
    if turn.outcome != "task":
        return _response(turn, task=None)
    turn = await _apply_course_term(turn, body.course_term, session, user.id)
    try:
        async with session.begin():
            task = await create_task(
                session,
                user_id=user.id,
                module=Module(turn.module),
                kind=Kind(turn.kind),
                params=turn.params,
                initial_status=TaskStatus(turn.status),
            )
    except InvalidTaskParams as exc:
        # Extraction output always passes these rules; this would be a schema mismatch bug.
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, str(exc)) from None
    return _response(turn, task=task)


async def _follow_up(
    body: ChatRequest,
    user: CurrentUser,
    session: AsyncSession,
    llm: anthropic.AsyncAnthropic,
    decider: Decider,
) -> ChatResponse:
    # Read in its own short transaction so none is held open during the LLM call. The
    # sessionmaker uses expire_on_commit=False, so `task` stays readable afterwards.
    try:
        async with session.begin():
            task = await load_task(session, user_id=user.id, task_id=body.task_id)
    except TaskNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "task not found") from None
    if task.version != body.expected_version:
        raise HTTPException(status.HTTP_409_CONFLICT, "task changed; reload it")
    if task.status != TaskStatus.NEEDS_INFO:
        raise HTTPException(status.HTTP_409_CONFLICT, "task is not waiting for info")

    pending = Pending(module=task.module, kind=task.kind, params=task.params)
    try:
        turn = await handle_message(body.message, llm=llm, decider=decider, pending=pending)
    except anthropic.APIError:
        raise _assistant_unavailable() from None
    if turn.outcome != "task":
        return _response(turn, task=task)
    turn = await _apply_course_term(turn, body.course_term, session, user.id)
    try:
        async with session.begin():
            task = await provide_info(
                session,
                user_id=user.id,
                task_id=task.id,
                expected_version=body.expected_version,
                params=turn.params,
                complete=turn.status == "ready",
            )
    except (VersionConflict, IllegalTransition):
        raise HTTPException(status.HTTP_409_CONFLICT, "task changed; reload it") from None
    except InvalidTaskParams as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, str(exc)) from None
    return _response(turn, task=task)


async def _apply_course_term(
    turn: ChatTurn, requested: str | None, session: AsyncSession, user_id: str
) -> ChatTurn:
    """Give a course task its effective semester, stored as `params.term`.

    Precedence: a semester named in the message (as extracted) > the request's `course_term`
    (the panel's selector) > the user's saved `course_term` preference > none (search time
    picks a default). A named semester is normalized ("spring 27" -> "Spring 2027") but never
    swapped for a supported one; unsupported terms are answered honestly at search time.
    """
    if turn.module != "courses" or turn.params is None:
        return turn
    params = dict(turn.params)
    named = parse_term(params.get("term"))
    if named:
        params["term"] = named[1]
    elif not params.get("term"):
        code = requested
        if code is None:
            async with session.begin():
                code = (await get_preferences(session, user_id))["course_term"]
        if code:
            params["term"] = SUPPORTED_TERMS[code]
    if params == turn.params:
        return turn
    reply = turn.reply
    if turn.status == "ready":  # restate the request with its semester
        reply = replies.confirmation("courses", turn.kind, CoursesParams.model_validate(params))
    return turn.model_copy(update={"params": params, "reply": reply})


def _assistant_unavailable() -> HTTPException:
    # Claude unreachable, rate-limited or erroring. Nothing was written; the client can retry.
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "assistant unavailable; try again")


def _response(turn: ChatTurn, *, task) -> ChatResponse:
    return ChatResponse(
        outcome=turn.outcome,
        reply=turn.reply,
        task=TaskOut.model_validate(task) if task is not None else None,
        missing=turn.missing,
        choices=[Module(m) for m in turn.choices],
    )
