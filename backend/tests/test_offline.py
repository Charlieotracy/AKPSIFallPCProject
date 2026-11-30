"""Offline extraction and routing: deterministic answers for the demo prompts."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.agent.jev import get_question
from app.agent.offline import OfflineDecider, OfflineLLM, extract_offline
from app.agent.orchestrator.extract import extract
from app.agent.orchestrator.schemas import CENTRAL
from app.courses.source import normalize_designation, normalize_section

NOW = datetime(2026, 11, 30, 9, 0, tzinfo=CENTRAL)  # a Monday


@pytest.mark.parametrize(
    ("message", "module"),
    [
        ("Find open sections of CS 354", "courses"),
        ("Watch CS 577 lecture 001 for an open seat", "courses"),
        ("Book my CS 354 midterm 1 at the CBTF on Dec 3, 2026 after 2pm", "cbtf"),
        ("Book my CS 354 exam", "cbtf"),
        ("Find a UHS appointment", "uhs"),
        ("Find Badgers basketball tickets", "tickets"),
        ("What's the weather today", "other"),
    ],
)
def test_route(message, module):
    decision = OfflineDecider()(message, {"route": get_question("route")})["route"]
    assert decision.answer == module
    assert decision.confidence >= 0.8


def test_close_call_is_below_threshold():
    decision = OfflineDecider()("exam tickets", {"route": get_question("route")})["route"]
    assert decision.confidence < 0.8


def test_cbtf_window():
    out = extract_offline("cbtf", "Book my CS 354 midterm 1 at the CBTF Thursday after 2", now=NOW)
    assert out.kind == "book"
    assert out.params.course == "CS 354" and out.params.exam == "Midterm 1"
    assert out.params.earliest.isoformat() == "2026-12-03T14:00:00-06:00"
    assert out.params.latest.isoformat() == "2026-12-03T23:59:00-06:00"


@pytest.mark.parametrize(
    ("message", "section", "open_only", "kind"),
    [
        ("Find open sections of CS 354", None, True, "search"),
        ("Watch CS 577 lecture 001 for an open seat", "LEC 001", False, "watch"),
        ("Find MATH 222 discussion 341", "DIS 341", False, "search"),
        ("find cs 577 lec 2", "LEC 002", False, "search"),
        ("Find sections of CS 354", None, False, "search"),
    ],
)
def test_course_sections_and_open_only(message, section, open_only, kind):
    out = extract_offline("courses", message, now=NOW)
    assert (out.kind, out.params.section, out.params.open_only) == (kind, section, open_only)


def test_uhs_never_keeps_free_text():
    out = extract_offline("uhs", "I have a bad cough and fever, need a doctor tomorrow", now=NOW)
    assert out.params.model_dump(mode="json") == {
        "category": "primary_care",
        "earliest": "2026-12-01T00:00:00-06:00",
        "latest": "2026-12-01T23:59:00-06:00",
    }


def test_tickets_never_book():
    out = extract_offline("tickets", "Buy me 2 football tickets vs Iowa under $60", now=NOW)
    assert out.kind == "search"
    assert (out.params.quantity, out.params.opponent, out.params.max_price) == (2, "Iowa", 60.0)


async def test_offline_llm_runs_through_extract_with_known_kind():
    llm = OfflineLLM()
    first = await extract("cbtf", "book my midterm", client=llm, now=NOW)
    assert first.missing == ["course"] and first.kind == "book"
    follow = await extract(
        "cbtf",
        "CS 354",
        client=llm,
        now=NOW,
        known={"kind": "book", "params": first.params.model_dump(mode="json")},
    )
    assert follow.params.course == "CS 354" and follow.kind == "book"
    assert follow.model == "offline-rules-v1"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("cs 577", "COMP SCI 577"),
        ("CompSci 354", "COMP SCI 354"),
        ("ECE 230", "E C E 230"),
        ("MATH222", "MATH 222"),
        ("hello", None),
    ],
)
def test_normalize_designation(text, expected):
    assert normalize_designation(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("lecture 1", "LEC 001"),
        ("Lec 001", "LEC 001"),
        ("discussion 301", "DIS 301"),
        ("lab 2", "LAB 002"),
        ("section 3", None),
    ],
)
def test_normalize_section(text, expected):
    assert normalize_section(text) == expected
