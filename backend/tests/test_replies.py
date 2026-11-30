"""Reply wording: follow-up questions and confirmations."""

from __future__ import annotations

from datetime import date, datetime, time

import pytest

from app.agent.orchestrator.replies import FOLLOW_UP_QUESTIONS, confirmation, follow_up
from app.agent.orchestrator.schemas import (
    CENTRAL,
    PARAMS_MODELS,
    CbtfParams,
    CoursesParams,
    TicketsParams,
    UhsParams,
)


def dt(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=CENTRAL)


def test_every_missing_field_has_a_question():
    blank = {
        "courses": CoursesParams(),
        "uhs": UhsParams(),
        "cbtf": CbtfParams(),
        "tickets": TicketsParams(),
    }
    assert set(blank) == set(PARAMS_MODELS)
    for module, params in blank.items():
        for name in params.missing_fields():
            assert (module, name) in FOLLOW_UP_QUESTIONS


def test_two_missing_fields_ask_both():
    assert follow_up("tickets", ["sport", "game"]) == (
        "Which sport: football, men's basketball, or women's basketball? "
        "Which game? An opponent or a date works."
    )


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        (CbtfParams(course="CS 354"), "your CS 354 exam at the CBTF"),
        (
            CbtfParams(course="CS 354", exam="Midterm", earliest=dt(19, 0), latest=dt(19, 23, 59)),
            "your CS 354 Midterm at the CBTF on Thu Nov 19",
        ),
        (
            CbtfParams(course="CS 354", earliest=dt(19, 0), latest=dt(19, 17)),
            "your CS 354 exam at the CBTF on Thu Nov 19 before 5 PM",
        ),
        (
            CbtfParams(
                course="CHEM 103", exam="Exam 3", earliest=dt(19, 10), latest=dt(19, 13, 30)
            ),
            "your CHEM 103 Exam 3 at the CBTF on Thu Nov 19 between 10 AM and 1:30 PM",
        ),
        (
            CbtfParams(course="CS 354", earliest=dt(19, 14), latest=dt(20, 17)),
            "your CS 354 exam at the CBTF between Thu Nov 19 2 PM and Fri Nov 20 5 PM",
        ),
        (
            CbtfParams(course="CS 354", latest=dt(20, 12)),
            "your CS 354 exam at the CBTF before Fri Nov 20 12 PM",
        ),
    ],
)
def test_cbtf_summaries(params, expected):
    assert (
        confirmation("cbtf", "search", params)
        == f"Got it: {expected}. I'll look for open sessions."
    )


def test_courses_summary_and_watch_next_step():
    params = CoursesParams(
        course="ECE 230", section="LEC 002", term="Spring 2027", days=["tue", "thu"]
    )
    assert confirmation("courses", "watch", params) == (
        "Got it: ECE 230 LEC 002 for Spring 2027 on Tue/Thu. I'll let you know when a seat opens."
    )


def test_courses_topic_search_with_a_start_time():
    params = CoursesParams(
        keywords="intro psych", days=["mon", "wed", "fri"], earliest_time=time(11)
    )
    assert confirmation("courses", "book", params) == (
        "Got it: intro psych on Mon/Wed/Fri starting after 11 AM. "
        "I'll find sections, and nothing gets enrolled until you confirm."
    )


def test_tickets_summary_says_we_never_buy():
    params = TicketsParams(sport="mens_basketball", opponent="Michigan", quantity=2, max_price=39.5)
    assert confirmation("tickets", "watch", params) == (
        "Got it: 2 men's basketball tickets vs Michigan, up to $39.50 each. "
        "I'll point you to the official ticket options. I never buy tickets."
    )


def test_single_ticket_on_a_date():
    params = TicketsParams(sport="football", game_date=date(2026, 11, 21), max_price=60)
    assert confirmation("tickets", "search", params).startswith(
        "Got it: 1 football ticket on Sat Nov 21, up to $60 each."
    )


def test_uhs_other_points_to_the_phone_line():
    reply = confirmation("uhs", "book", UhsParams(category="other"))
    assert reply == (
        "Got it: a UHS appointment. I'll point you to the right way to book it; nothing is "
        "booked without you. Some appointment types can only be booked by phone at 608-265-5600."
    )


def test_replies_have_no_em_dashes():
    from pathlib import Path

    from app.agent.orchestrator import replies

    assert chr(0x2014) not in Path(replies.__file__).read_text(encoding="utf-8")
