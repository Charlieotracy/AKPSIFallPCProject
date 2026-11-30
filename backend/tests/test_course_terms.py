"""Course-search semester: selector -> request -> task -> UW lookup -> labelled cards.

Precedence: semester named in the message > request `course_term` > saved preference.
Only Fall 2026 (1272) and Spring 2027 (1274) are searched; data for another term is never shown
under the requested one.
"""

from __future__ import annotations

import pytest

from app.courses.terms import parse_term
from tests.test_live_courses import COURSE, trimmed

ECE = "Find sections of ECE 230"


@pytest.fixture
async def live_client(make_client, test_settings, engine):
    settings = test_settings.model_copy(update={"course_source": "browser"})
    async with make_client(settings) as c:
        yield c


async def chat(client, message: str, **extra) -> dict:
    response = await client.post("/chat", json={"message": message, **extra})
    assert response.status_code == 200, response.text
    return response.json()


async def run(client, task: dict) -> dict:
    response = await client.post(
        f"/tasks/{task['id']}/run", json={"expected_version": task["version"]}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def search(client, message: str, **extra) -> tuple[dict, dict]:
    body = await chat(client, message, **extra)
    assert body["task"]["status"] == "ready", body
    return body, await run(client, body["task"])


def packages_for(term: str) -> list[dict]:
    """The captured E C E 230 packages, relabelled to `term`."""
    return [{**p, "termCode": term} for p in trimmed("packages-open.json")]


async def post_result(client, task: dict, course: dict, packages: list[dict]) -> dict:
    response = await client.post(
        f"/tasks/{task['id']}/course-result",
        json={
            "expected_version": task["version"],
            "outcome": "found",
            "course": course,
            "packages": packages,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Spring 2027", ("1274", "Spring 2027")),
        ("cs 354 spring 27", ("1274", "Spring 2027")),
        ("Fall '26", ("1272", "Fall 2026")),
        ("fall26", ("1272", "Fall 2026")),
        ("Fall 2030", ("1312", "Fall 2030")),
        ("next semester", None),
        (None, None),
    ],
)
def test_parse_term(text, expected):
    assert parse_term(text) == expected


@pytest.mark.parametrize(("code", "name"), [("1272", "Fall 2026"), ("1274", "Spring 2027")])
async def test_selected_semester_reaches_the_uw_lookup(live_client, code, name):
    body, started = await search(live_client, ECE, course_term=code)
    assert body["task"]["params"]["term"] == name
    assert name in body["reply"]
    assert started["adapter"]["term_code"] == code
    assert started["adapter"]["term_name"] == name
    assert name in started["reply"]


@pytest.mark.parametrize(
    ("message", "selected", "code"),
    [
        (f"{ECE} for Spring 2027", "1272", "1274"),
        (f"{ECE} fall 26", "1274", "1272"),
    ],
)
async def test_semester_in_the_message_overrides_the_selector(live_client, message, selected, code):
    _, started = await search(live_client, message, course_term=selected)
    assert started["adapter"]["term_code"] == code


async def test_saved_preference_is_the_default_and_request_beats_it(live_client):
    assert (await live_client.put("/preferences", json={"course_term": "1274"})).status_code == 200
    # A partial update elsewhere in Settings must not clear the semester.
    await live_client.put("/preferences", json={"preferred_time": "evening"})
    prefs = (await live_client.get("/preferences")).json()
    assert prefs["course_term"] == "1274" and prefs["preferred_time"] == "evening"

    _, started = await search(live_client, ECE)
    assert started["adapter"]["term_code"] == "1274"
    _, started = await search(live_client, ECE, course_term="1272")
    assert started["adapter"]["term_code"] == "1272"


async def test_follow_up_answer_gets_the_selected_semester(live_client):
    first = await chat(live_client, "Find a course", course_term="1274")
    task = first["task"]
    assert task["status"] == "needs_info"
    answer = await chat(
        live_client,
        "ECE 230",
        task_id=task["id"],
        expected_version=task["version"],
        course_term="1274",
    )
    assert answer["task"]["params"]["term"] == "Spring 2027"
    assert (await run(live_client, answer["task"]))["adapter"]["term_code"] == "1274"


async def test_other_semesters_are_refused_not_remapped(live_client):
    body, started = await search(live_client, f"{ECE} for Fall 2030", course_term="1274")
    assert body["task"]["params"]["term"] == "Fall 2030"
    assert started["adapter"] is None
    assert started["task"]["status"] == "done"
    assert "covers Fall 2026 and Spring 2027" in started["reply"]
    assert "Fall 2030 isn't available" in started["reply"]


async def test_invalid_course_term_is_422(live_client):
    response = await live_client.post("/chat", json={"message": ECE, "course_term": "1276"})
    assert response.status_code == 422
    assert (await live_client.put("/preferences", json={"course_term": "1276"})).status_code == 422


@pytest.mark.parametrize(("code", "name"), [("1272", "Fall 2026"), ("1274", "Spring 2027")])
async def test_cards_are_labelled_with_the_searched_semester(live_client, code, name):
    _, started = await search(live_client, ECE, course_term=code)
    result = await post_result(
        live_client, started["task"], {**COURSE, "term_code": code}, packages_for(code)
    )
    assert result["candidates"]
    assert {c["data"]["term_code"] for c in result["candidates"]} == {code}
    assert {c["data"]["term_name"] for c in result["candidates"]} == {name}
    assert f"for {name} (live" in result["reply"]


async def test_wrong_term_course_is_not_shown_as_the_requested_one(live_client):
    _, started = await search(live_client, ECE, course_term="1274")
    result = await post_result(
        live_client, started["task"], {**COURSE, "term_code": "1272"}, packages_for("1272")
    )
    assert result["candidates"] == []
    assert result["task"]["status"] == "done"
    assert "for Fall 2026, not Spring 2027" in result["reply"]


async def test_wrong_term_packages_are_dropped(live_client):
    _, started = await search(live_client, ECE, course_term="1274")
    mixed = packages_for("1274")[:1] + packages_for("1272")[1:]
    result = await post_result(live_client, started["task"], {**COURSE, "term_code": "1274"}, mixed)
    assert len(result["candidates"]) == 1
    assert result["candidates"][0]["data"]["term_code"] == "1274"


async def test_fixture_mode_never_relabels_its_catalog(client):
    _, fall = await search(client, "Find sections of CS 354", course_term="1272")
    assert fall["candidates"] == []
    assert "only covers Spring 2027, not Fall 2026" in fall["reply"]
    _, spring = await search(client, "Find sections of CS 354", course_term="1274")
    assert {c["data"]["term_name"] for c in spring["candidates"]} == {"Spring 2027"}


async def test_non_course_tasks_ignore_the_semester(client):
    body = await chat(client, "Book my CS 354 midterm 1 at the CBTF", course_term="1274")
    assert body["task"]["module"] == "cbtf"
    assert "term" not in body["task"]["params"]
