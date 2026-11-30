"""Everything task actions need besides the DB session, built once in create_app()."""

from __future__ import annotations

from dataclasses import dataclass

from app.agent.orchestrator.chat import Decider
from app.courses.source import FixtureCourseSource

CBTF_FIXTURE_PATH = "/fixtures/prairietest/exam-slots.html"
UHS_PHONE = "608-265-5600"


@dataclass
class AppContext:
    decider: Decider
    jev_enabled: bool  # a Jev provider is configured; rank_fit / success answers are used
    course_source: FixtureCourseSource
    fixtures_enabled: bool  # saved fixture pages are served (local/test only)
    confirm_ttl_seconds: int = 300
    watch_poll_seconds: int = 60
    live_courses: bool = False  # COURSE_SOURCE=browser: the extension fetches course data


# Honest next steps for things this build does not automate. Shown verbatim to the user.
HANDOFFS: dict[str, dict[str, str | None]] = {
    "uhs": {
        "reason": "uhs_not_automated",
        "message": (
            "Booking at UHS needs your own NetID sign-in, and this build doesn't automate MyUHS. "
            f"Book online through MyUHS, or call UHS at {UHS_PHONE}. Some appointment types "
            "can only be booked by phone."
        ),
        "url": "https://www.uhs.wisc.edu/",
        "phone": UHS_PHONE,
    },
    "tickets": {
        "reason": "tickets_never_bought",
        "message": (
            "Jev never buys tickets, and this build has no resale-listing feed. Student tickets "
            "and transfers go through your official UW Badgers account and app; avoid "
            "third-party sellers you can't verify."
        ),
        "url": "https://uwbadgers.com/",
        "phone": None,
    },
    "courses_enroll": {
        "reason": "enroll_not_automated",
        "message": (
            "Enrolling needs your NetID sign-in in Course Search & Enroll, which this build "
            "doesn't automate. Add class number {class_number} to your cart there and enroll "
            "yourself."
        ),
        "url": "https://enroll.wisc.edu/",
        "phone": None,
    },
    "courses_watch_live": {
        "reason": "live_watch_not_built",
        "message": (
            "Seat watching on live UW course data isn't built yet (the team is waiting on UW "
            "IT's permission to poll). Ask me to find sections and I'll show current seats, or "
            "check Course Search & Enroll."
        ),
        "url": "https://public.enroll.wisc.edu/",
        "phone": None,
    },
    "cbtf_watch": {
        "reason": "cbtf_watch_not_built",
        "message": (
            "Watching for CBTF slots needs a signed-in exam-scheduling session, which isn't "
            "built yet. Ask me to book instead and I'll show the open sessions."
        ),
        "url": None,
        "phone": None,
    },
    "cbtf_live": {
        "reason": "cbtf_live_not_enabled",
        "message": (
            "Live CBTF booking isn't enabled: UW's exam-scheduling system is unconfirmed, so "
            "this build only books against a saved local fixture page. Reserve your slot "
            "through your course's official CBTF instructions."
        ),
        "url": None,
        "phone": None,
    },
}


def handoff(key: str, **fmt: object) -> dict[str, str | None]:
    entry = dict(HANDOFFS[key])
    entry["message"] = str(entry["message"]).format(**fmt) if fmt else entry["message"]
    return {"type": "handoff", **entry}
