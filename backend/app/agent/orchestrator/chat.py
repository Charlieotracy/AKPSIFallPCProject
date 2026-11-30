"""One chat message through request flow steps 1 to 3: route, extract, readiness.

    message ──► Jev `route` (skipped if the side panel already knows the module)
            ──► extract() fills the module's params
            ──► missing_fields()? ask a follow-up, task waits in needs_info
            ──► else Jev `ready` (first turn only); a confident "no" asks one refine question
            ──► otherwise ready

`handle_message()` is what POST /chat calls. It decides what kind of turn this is and writes
the reply. It never touches the database: the route creates or updates the task from the
returned `ChatTurn`.

Jev decisions go through Ari's `decide()` (sync, so it runs in a worker thread). Below the
`route` threshold the user is asked to pick a module. A `ready` answer below threshold does
not block: missing_fields() already guarantees the required fields, searching is read-only,
and nothing is booked without confirmation, so an unsure `ready` falls back to that rule.

Nothing here logs the message text (it may hold health details).
"""

from __future__ import annotations

import asyncio
import functools
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal

import anthropic
from pydantic import BaseModel, Field

from app.agent.jev import (
    AnthropicFallback,
    Decision,
    HeuristicFallback,
    JevClient,
    Question,
    decide,
    get_question,
    passes_threshold,
)

from . import replies
from .extract import ExtractionError, extract
from .schemas import PARAMS_MODELS, Kind, Module, merge_params

log = logging.getLogger(__name__)

Decider = Callable[[str | dict, dict[str, Question]], dict[str, Decision]]
TurnOutcome = Literal["task", "clarify_module", "out_of_scope", "rephrase"]


class Pending(BaseModel):
    """A needs_info task the message answers. Built from the task row, not from chat history."""

    module: Module
    kind: Kind
    params: dict[str, Any]


class ChatTurn(BaseModel):
    """What to do with one message.

    outcome:
      task            create the task (new message) or update it (follow-up) with these fields
      clarify_module  routing was unsure; show `choices` and resend the message with a module
      out_of_scope    not something the assistant handles
      rephrase        extraction failed; nothing is written
    """

    outcome: TurnOutcome
    reply: str
    module: Module | None = None
    kind: Kind | None = None
    params: dict[str, Any] | None = None  # JSON-ready, the shape stored in tasks.params
    status: Literal["needs_info", "ready"] | None = None
    missing: list[str] = Field(default_factory=list)
    choices: list[Module] = Field(default_factory=list)


def build_decider(
    *,
    jev_api_key: str | None = None,
    jev_base_url: str | None = None,
    openrouter_key: str | None = None,
    openrouter_model: str = "typesafe/jev-1.14",
    anthropic_api_key: str | None = None,
) -> Decider:
    """Jev first; Claude as the fallback classifier when a key is set, else the offline one."""
    client = JevClient(
        base_url=jev_base_url, api_key=jev_api_key,
        openrouter_key=openrouter_key, openrouter_model=openrouter_model,
    )
    fallback = (
        AnthropicFallback(api_key=anthropic_api_key) if anthropic_api_key else HeuristicFallback()
    )
    return functools.partial(decide, client=client, fallback=fallback)


async def handle_message(
    message: str,
    *,
    llm: anthropic.AsyncAnthropic,
    decider: Decider,
    module: Module | None = None,
    pending: Pending | None = None,
    now: datetime | None = None,
) -> ChatTurn:
    if pending is not None:
        return await _answer_follow_up(message, pending, llm=llm, now=now)

    if module is None:
        routed = await _route(message, decider)
        if routed is None:
            return ChatTurn(
                outcome="clarify_module",
                reply=replies.CLARIFY_MODULE,
                choices=list(replies.MODULE_CHOICES),
            )
        if routed == "other":
            return ChatTurn(outcome="out_of_scope", reply=replies.OUT_OF_SCOPE)
        module = routed

    try:
        result = await extract(module, message, client=llm, now=now)
    except ExtractionError:
        log.info("chat module=%s outcome=rephrase", module)
        return ChatTurn(outcome="rephrase", reply=replies.REPHRASE, module=module)

    params = result.params
    if result.missing:
        status, reply = "needs_info", replies.follow_up(module, result.missing)
    elif await _jev_says_not_ready(module, result.kind, params.model_dump(mode="json"), decider):
        status, reply = "needs_info", replies.REFINE_QUESTIONS[module]
    else:
        status, reply = "ready", replies.confirmation(module, result.kind, params)

    log.info(
        "chat module=%s kind=%s status=%s missing=%s", module, result.kind, status, result.missing
    )
    return ChatTurn(
        outcome="task",
        reply=reply,
        module=module,
        kind=result.kind,
        params=params.model_dump(mode="json"),
        status=status,
        missing=result.missing,
    )


async def _answer_follow_up(
    message: str, pending: Pending, *, llm: anthropic.AsyncAnthropic, now: datetime | None
) -> ChatTurn:
    module, kind = pending.module, pending.kind
    known = PARAMS_MODELS[module].model_validate(pending.params)
    try:
        result = await extract(
            module,
            message,
            client=llm,
            now=now,
            known={"kind": kind, "params": known.model_dump(mode="json")},
        )
    except ExtractionError:
        log.info("chat follow-up module=%s outcome=rephrase", module)
        return ChatTurn(outcome="rephrase", reply=replies.REPHRASE, module=module, kind=kind)

    # The task's kind is fixed; a different kind is a new request, not an answer.
    merged = merge_params(module, pending.params, result.params)
    missing = merged.missing_fields()
    if missing:
        status, reply = "needs_info", replies.follow_up(module, missing)
    else:
        status, reply = "ready", replies.confirmation(module, kind, merged)

    log.info("chat follow-up module=%s status=%s missing=%s", module, status, missing)
    return ChatTurn(
        outcome="task",
        reply=reply,
        module=module,
        kind=kind,
        params=merged.model_dump(mode="json"),
        status=status,
        missing=missing,
    )


async def _route(message: str, decider: Decider) -> Module | Literal["other"] | None:
    """The routed module, "other", or None when unsure (below threshold or the call failed)."""
    try:
        decisions = await asyncio.to_thread(decider, message, {"route": get_question("route")})
        decision = decisions["route"]
    except Exception as exc:  # noqa: BLE001 - Jev 4xx, bad response shape, fallback failing
        log.warning("route decision failed: %s", type(exc).__name__)
        return None
    log.info(
        "route answer=%s confidence=%.2f source=%s",
        decision.answer,
        decision.confidence,
        decision.source,
    )
    if not passes_threshold("route", decision.confidence):
        return None
    if decision.answer == "other" or decision.answer in replies.MODULE_CHOICES:
        return decision.answer
    return None


async def _jev_says_not_ready(
    module: Module, kind: Kind, params: dict[str, Any], decider: Decider
) -> bool:
    # State is schema-shaped params only, never the message (no UHS visit reasons).
    state = {"module": module, "kind": kind, "params": params}
    try:
        decisions = await asyncio.to_thread(decider, state, {"ready": get_question("ready")})
        decision = decisions["ready"]
    except Exception as exc:  # noqa: BLE001 - an unsure `ready` must never block a request
        log.warning("ready decision failed: %s", type(exc).__name__)
        return False
    said_no = decision.answer is False or str(decision.answer).lower() == "false"
    return said_no and passes_threshold("ready", decision.confidence)
