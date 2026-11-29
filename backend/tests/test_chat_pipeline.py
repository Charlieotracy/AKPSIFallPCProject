"""handle_message(): route, extract, readiness, follow-ups. No database, no network."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.agent.orchestrator import Pending, handle_message
from app.agent.orchestrator.replies import CLARIFY_MODULE, OUT_OF_SCOPE, REFINE_QUESTIONS, REPHRASE
from app.agent.orchestrator.schemas import (
    CENTRAL,
    CbtfExtraction,
    CbtfParams,
    TicketsExtraction,
    TicketsParams,
    UhsExtraction,
    UhsParams,
    merge_params,
)
from tests.chat_fakes import FakeDecider, FakeLLM

NOW = datetime(2026, 11, 16, 10, 0, tzinfo=CENTRAL)  # Monday
CBTF_MIDTERM = CbtfExtraction(
    kind="book",
    params=CbtfParams(
        course="CS 354",
        exam="Midterm",
        earliest=datetime(2026, 11, 19, 14, 0, tzinfo=CENTRAL),
        latest=datetime(2026, 11, 19, 23, 59, tzinfo=CENTRAL),
    ),
)


async def test_confident_route_extract_and_ready_make_a_ready_task():
    llm = FakeLLM(CBTF_MIDTERM)
    decider = FakeDecider(route=("cbtf", 0.95), ready=(True, 0.9))

    turn = await handle_message(
        "Book my CS 354 midterm Thursday after 2", llm=llm, decider=decider, now=NOW
    )

    assert (turn.outcome, turn.module, turn.kind, turn.status) == ("task", "cbtf", "book", "ready")
    assert turn.missing == []
    assert turn.params["course"] == "CS 354"
    assert turn.params["earliest"] == "2026-11-19T14:00:00-06:00"
    assert turn.reply == (
        "Got it: your CS 354 Midterm at the CBTF on Thu Nov 19 after 2 PM. "
        "I'll find open sessions, and nothing gets booked until you confirm."
    )
    assert decider.asked() == ["route", "ready"]


async def test_route_below_threshold_asks_which_module_without_extracting():
    llm = FakeLLM()
    turn = await handle_message(
        "thursday after 2", llm=llm, decider=FakeDecider(route=("cbtf", 0.5))
    )
    assert turn.outcome == "clarify_module"
    assert turn.reply == CLARIFY_MODULE
    assert turn.choices == ["courses", "uhs", "cbtf", "tickets"]
    assert llm.calls == []


async def test_route_failure_also_asks_which_module():
    turn = await handle_message("hi", llm=FakeLLM(), decider=FakeDecider())  # KeyError inside
    assert turn.outcome == "clarify_module"


async def test_confident_other_is_out_of_scope():
    turn = await handle_message(
        "pay my parking ticket", llm=FakeLLM(), decider=FakeDecider(route=("other", 0.9))
    )
    assert (turn.outcome, turn.reply, turn.params) == ("out_of_scope", OUT_OF_SCOPE, None)


async def test_explicit_module_skips_route():
    decider = FakeDecider(ready=(True, 0.9))
    turn = await handle_message(
        "Book my CS 354 midterm", llm=FakeLLM(CBTF_MIDTERM), decider=decider, module="cbtf", now=NOW
    )
    assert turn.outcome == "task"
    assert decider.asked() == ["ready"]


async def test_missing_field_asks_follow_up_without_calling_ready():
    llm = FakeLLM(CbtfExtraction(kind="book", params=CbtfParams(exam="Midterm")))
    decider = FakeDecider(route=("cbtf", 0.95))

    turn = await handle_message("reserve a slot for my midterm", llm=llm, decider=decider, now=NOW)

    assert (turn.status, turn.missing) == ("needs_info", ["course"])
    assert turn.reply == "Which course is the exam for?"
    assert decider.asked() == ["route"]


async def test_confident_not_ready_asks_one_refine_question():
    decider = FakeDecider(route=("cbtf", 0.95), ready=(False, 0.9))
    turn = await handle_message("x", llm=FakeLLM(CBTF_MIDTERM), decider=decider, now=NOW)
    assert (turn.status, turn.missing) == ("needs_info", [])
    assert turn.reply == REFINE_QUESTIONS["cbtf"]


@pytest.mark.parametrize("ready", [(False, 0.4), ("false", 0.5), (True, 0.1)])
async def test_unsure_ready_does_not_block(ready):
    decider = FakeDecider(route=("cbtf", 0.95), ready=ready)
    turn = await handle_message("x", llm=FakeLLM(CBTF_MIDTERM), decider=decider, now=NOW)
    assert turn.status == "ready"


async def test_ready_failure_does_not_block():
    decider = FakeDecider(route=("cbtf", 0.95))  # no "ready" answer -> KeyError
    turn = await handle_message("x", llm=FakeLLM(CBTF_MIDTERM), decider=decider, now=NOW)
    assert turn.status == "ready"


async def test_refusal_asks_to_rephrase():
    turn = await handle_message("x", llm=FakeLLM(None), decider=FakeDecider(route=("uhs", 0.9)))
    assert (turn.outcome, turn.reply, turn.params) == ("rephrase", REPHRASE, None)


async def test_uhs_reason_never_reaches_jev_ready_or_the_reply():
    message = "I've had a rash on my arm for a week, book UHS for tomorrow afternoon"
    llm = FakeLLM(
        UhsExtraction(
            kind="book",
            params=UhsParams(
                category="primary_care",
                earliest=datetime(2026, 11, 17, 12, 0, tzinfo=CENTRAL),
                latest=datetime(2026, 11, 17, 17, 0, tzinfo=CENTRAL),
            ),
        )
    )
    decider = FakeDecider(route=("uhs", 0.95), ready=(True, 0.9))

    turn = await handle_message(message, llm=llm, decider=decider, now=NOW)

    ready_state = decider.calls[1][0]
    assert "rash" not in str(ready_state)
    assert "rash" not in turn.reply
    assert set(turn.params) == {"category", "earliest", "latest"}
    assert turn.reply.startswith(
        "Got it: a UHS primary care appointment on Tue Nov 17 between 12 PM and 5 PM."
    )


# --- follow-up answers -------------------------------------------------------------------


async def test_follow_up_fills_the_missing_field_and_keeps_known_values():
    pending = Pending(module="cbtf", kind="book", params={"course": None, "exam": "Midterm"})
    # Claude returns a different kind and drops the exam; the task's kind and exam win.
    llm = FakeLLM(CbtfExtraction(kind="search", params=CbtfParams(course="CS 354")))

    turn = await handle_message("CS 354", llm=llm, decider=FakeDecider(), pending=pending, now=NOW)

    assert (turn.status, turn.kind, turn.missing) == ("ready", "book", [])
    assert (turn.params["course"], turn.params["exam"]) == ("CS 354", "Midterm")
    assert "<known>" in llm.user_turns()[0]
    assert turn.reply.startswith("Got it: your CS 354 Midterm at the CBTF.")


async def test_partial_follow_up_stays_in_needs_info_and_asks_what_is_left():
    pending = Pending(module="tickets", kind="watch", params={})
    llm = FakeLLM(TicketsExtraction(kind="watch", params=TicketsParams(sport="football")))

    turn = await handle_message("football", llm=llm, decider=FakeDecider(), pending=pending)

    assert (turn.status, turn.missing) == ("needs_info", ["game"])
    assert turn.params["sport"] == "football"
    assert turn.reply == "Which game? An opponent or a date works."


async def test_follow_up_never_calls_jev():
    decider = FakeDecider()
    pending = Pending(module="cbtf", kind="book", params={"exam": "Midterm"})
    llm = FakeLLM(CbtfExtraction(kind="book", params=CbtfParams(course="CS 354")))
    await handle_message("CS 354", llm=llm, decider=decider, pending=pending)
    assert decider.calls == []


async def test_follow_up_refusal_asks_to_rephrase():
    pending = Pending(module="cbtf", kind="book", params={"exam": "Midterm"})
    turn = await handle_message("x", llm=FakeLLM(None), decider=FakeDecider(), pending=pending)
    assert turn.outcome == "rephrase"


def test_merge_keeps_known_values_unless_the_answer_changes_them():
    merged = merge_params(
        "tickets",
        {"sport": "football", "opponent": "Iowa", "quantity": 2},
        TicketsParams(opponent="Ohio State", quantity=2),
    )
    assert (merged.sport, merged.opponent, merged.quantity) == ("football", "Ohio State", 2)


def test_merge_keeps_a_known_quantity_when_the_answer_falls_back_to_the_default():
    merged = merge_params("tickets", {"quantity": 2}, TicketsParams(sport="football"))
    assert (merged.sport, merged.quantity) == ("football", 2)
