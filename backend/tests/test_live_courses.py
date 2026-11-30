"""COURSE_SOURCE=browser: the extension fetches UW's course data and the backend ranks it.

Packages come from the team's real capture (E C E 230, term 1272) in the watch-service test
resources, trimmed the way extension/lib/adapters/enrollLive.ts trims them.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from app.courses.live import parse_live_packages, resolve_term, term_code

ENROLL = Path(__file__).resolve().parents[2] / "services/watch-service/src/test/resources/enroll"
COURSE = {
    "term_code": "1272",
    "subject_code": "320",
    "course_id": "006287",
    "designation": "E C E 230",
    "title": "Circuit Analysis",
}


def trimmed(name: str) -> list[dict]:
    out = []
    for p in json.loads((ENROLL / name).read_text(encoding="utf-8")):
        status = p.get("packageEnrollmentStatus") or {}
        out.append(
            {
                "termCode": str(p["termCode"]),
                "subjectCode": str(p["subjectCode"]),
                "courseId": str(p["courseId"]),
                "enrollmentClassNumber": p["enrollmentClassNumber"],
                "packageEnrollmentStatus": {
                    k: status.get(k) for k in ("status", "availableSeats", "waitlistTotal")
                },
                "enrollmentPackageUniqueId": {
                    "packageId": (p.get("enrollmentPackageUniqueId") or {}).get("packageId")
                },
                "sections": [
                    {
                        "type": s["type"],
                        "sectionNumber": s["sectionNumber"],
                        "classMeetings": [
                            {
                                k: m.get(k)
                                for k in (
                                    "meetingType",
                                    "meetingTimeStart",
                                    "meetingTimeEnd",
                                    "meetingDaysList",
                                )
                            }
                            for m in s.get("classMeetings") or []
                        ],
                    }
                    for s in p.get("sections") or []
                ],
            }
        )
    return out


@pytest.fixture
async def live_client(make_client, test_settings, engine):
    settings = test_settings.model_copy(update={"course_source": "browser"})
    async with make_client(settings) as c:
        yield c


async def start(client, message: str) -> dict:
    chat = (await client.post("/chat", json={"message": message})).json()
    assert chat["task"]["status"] == "ready", chat
    task = chat["task"]
    response = await client.post(
        f"/tasks/{task['id']}/run", json={"expected_version": task["version"]}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def post_result(client, task: dict, **body) -> dict:
    response = await client.post(
        f"/tasks/{task['id']}/course-result", json={"expected_version": task["version"], **body}
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_term_codes():
    assert term_code("fall", 2026) == "1272"
    assert term_code("spring", 2027) == "1274"
    assert term_code("summer", 2027) == "1276"
    assert resolve_term("Spring 2027", date(2026, 11, 30)) == ("1274", "Spring 2027")
    assert resolve_term(None, date(2026, 11, 30)) == ("1272", "Fall 2026")
    assert resolve_term(None, date(2027, 2, 1)) == ("1274", "Spring 2027")
    assert resolve_term("next term", date(2027, 7, 1)) == ("1276", "Summer 2027")


def test_live_meeting_times_are_central():
    sections = parse_live_packages(
        trimmed("packages-open.json"), designation="E C E 230", title="Circuit Analysis"
    )
    starts = {m.start.strftime("%H:%M") for s in sections for m in s.meetings}
    # 69600000 ms is 19:20 UTC on 1970-01-01, which is 1:20 PM Central.
    assert "13:20" in starts
    assert all(6 <= int(t[:2]) <= 21 for t in starts), starts


async def test_status_reports_browser_source(live_client):
    assert (await live_client.get("/status")).json()["course_source"] == "browser"


async def test_run_asks_the_extension_to_search(live_client):
    result = await start(live_client, "Find sections of ECE 230")
    assert result["task"]["status"] == "searching"
    assert result["candidates"] == []
    adapter = result["adapter"]
    assert adapter["site"] == "enroll_live"
    assert adapter["op"] == "search"
    assert adapter["designation"] == "E C E 230"
    assert adapter["query"] == "E C E 230"
    assert len(adapter["term_code"]) == 4


async def test_live_packages_are_ranked_into_cards(live_client):
    started = await start(live_client, "Find sections of ECE 230")
    result = await post_result(
        live_client,
        started["task"],
        outcome="found",
        course=COURSE,
        packages=trimmed("packages-open.json"),
    )
    assert result["task"]["status"] == "done"
    cards = result["candidates"]
    assert len(cards) == 2
    assert all(c["data"]["source"] == "live" for c in cards)
    assert all(c["data"]["watchable"] is False for c in cards)
    assert {c["data"]["class_number"] for c in cards} == {35921, 29465}
    assert {c["data"]["open_seats"] for c in cards} == {43, 14}
    assert "live from UW's public course search" in result["reply"]
    assert "fixture" not in result["reply"]


async def test_full_sections_rank_below_open_ones(live_client):
    started = await start(live_client, "Find open sections of ECE 230")
    packages = trimmed("packages-open.json")
    packages[0]["packageEnrollmentStatus"] = {
        "status": "CLOSED",
        "availableSeats": 0,
        "waitlistTotal": 0,
    }
    result = await post_result(
        live_client, started["task"], outcome="found", course=COURSE, packages=packages
    )
    cards = result["candidates"]
    assert cards[0]["data"]["status"] == "OPEN"
    assert cards[1]["data"]["group"] == "alternative"


async def test_packages_of_another_course_are_dropped(live_client):
    started = await start(live_client, "Find sections of ECE 230")
    packages = trimmed("packages-open.json")
    packages[0]["courseId"] = "999999"
    result = await post_result(
        live_client, started["task"], outcome="found", course=COURSE, packages=packages
    )
    assert len(result["candidates"]) == 1


async def test_not_found_and_error(live_client, sessionmaker):
    started = await start(live_client, "Find sections of ECE 230")
    result = await post_result(live_client, started["task"], outcome="not_found")
    assert result["task"]["status"] == "done"
    assert "couldn't find" in result["reply"]

    started = await start(live_client, "Find sections of ECE 230")
    result = await post_result(live_client, started["task"], outcome="error")
    assert result["task"]["status"] == "failed"


async def test_live_watch_is_an_honest_handoff(live_client):
    result = await start(live_client, "Watch CS 577 lecture 001 for an open seat")
    assert result["task"]["status"] == "handed_off"
    assert result["handoff"]["reason"] == "live_watch_not_built"
    assert result["adapter"] is None


async def test_course_result_is_refused_in_fixture_mode_and_on_stale_versions(
    client, live_client
):
    # Fixture mode: a course search finishes in `run`, so there is nothing to post to.
    chat = (await client.post("/chat", json={"message": "Find sections of CS 577"})).json()
    done = (
        await client.post(
            f"/tasks/{chat['task']['id']}/run",
            json={"expected_version": chat["task"]["version"]},
        )
    ).json()
    refused = await client.post(
        f"/tasks/{done['task']['id']}/course-result",
        json={"expected_version": done["task"]["version"], "outcome": "not_found"},
    )
    assert refused.status_code == 409

    started = await start(live_client, "Find sections of ECE 230")
    stale = await live_client.post(
        f"/tasks/{started['task']['id']}/course-result",
        json={"expected_version": started["task"]["version"] - 1, "outcome": "not_found"},
    )
    assert stale.status_code == 409


async def test_unknown_fields_are_rejected(live_client):
    started = await start(live_client, "Find sections of ECE 230")
    packages = trimmed("packages-open.json")
    packages[0]["instructor"] = {"name": "someone"}
    response = await live_client.post(
        f"/tasks/{started['task']['id']}/course-result",
        json={
            "expected_version": started["task"]["version"],
            "outcome": "found",
            "course": COURSE,
            "packages": packages,
        },
    )
    assert response.status_code == 422
