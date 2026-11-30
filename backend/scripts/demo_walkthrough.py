"""Reproducible demo walkthrough over HTTP: the exact steps in docs/demo-script.md.

    uv run python scripts/demo_walkthrough.py --base-url http://127.0.0.1:8000 [--token ...]

Needs a local/test backend (fixture routes on). It plays the side panel's role, including the
CBTF adapter (it reads the saved fixture page the same way the content script does), and
asserts every expected result, exiting 1 on the first mismatch. It changes fixture seat counts
and resets them at the end; it creates tasks and a watch for the identity it runs as.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # backend/, for tests.fixture_pages
from tests.fixture_pages import confirmation_for, parse_exam_slots

CBTF_PROMPT = "Book my CS 354 midterm 1 at the CBTF on Dec 3, 2026 after 2pm"


class Demo:
    def __init__(self, base_url: str, token: str | None) -> None:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.http = httpx.Client(base_url=base_url, headers=headers, timeout=30)
        self.step = 0

    def say(self, text: str) -> None:
        print(f"    {text}")

    def title(self, text: str) -> None:
        self.step += 1
        print(f"\n[{self.step}] {text}")

    def expect(self, ok: bool, what: str) -> None:
        print(f"    {'PASS' if ok else 'FAIL'}  {what}")
        if not ok:
            sys.exit(1)

    def call(self, method: str, path: str, json=None, status: int = 200):
        response = self.http.request(method, path, json=json)
        if response.status_code != status:
            print(f"    FAIL  {method} {path} -> {response.status_code}: {response.text[:300]}")
            sys.exit(1)
        return (
            response.json()
            if response.content and "json" in response.headers.get("content-type", "")
            else response
        )

    def chat_and_run(self, message: str) -> dict:
        print(f'    user> "{message}"')
        body = self.call("POST", "/chat", {"message": message})
        self.say(f"jev>  {body['reply']}")
        task = body["task"]
        self.expect(task is not None and task["status"] == "ready", "task is ready")
        result = self.call(
            "POST", f"/tasks/{task['id']}/run", {"expected_version": task["version"]}
        )
        self.say(f"jev>  {result['reply']}")
        return result

    def cards(self, result: dict) -> None:
        for c in result["candidates"]:
            d = c["data"]
            group = d.get("group", "result")
            self.say(
                f"  #{c['rank']} [{group}] {c['label']}  fit={c['fit']:.2f}  {d.get('reasons')}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--token", default=None)
    args = parser.parse_args()
    demo = Demo(args.base_url, args.token)

    demo.title("Backend status")
    status = demo.call("GET", "/status")
    demo.say(str(status))
    demo.expect(status["fixtures"] is True, "fixture routes are on (local/test backend)")
    demo.call("POST", "/dev/fixtures/reset")
    demo.call("PUT", "/preferences", {"preferred_time": "any", "avoid_fridays": False})

    demo.title("Courses: open-only search, ranked cards, full sections kept separate")
    result = demo.chat_and_run("Find open sections of CS 354")
    demo.cards(result)
    results = [c for c in result["candidates"] if c["data"]["group"] == "result"]
    alternatives = [c for c in result["candidates"] if c["data"]["group"] == "alternative"]
    demo.expect(all(c["data"]["status"] == "OPEN" for c in results), "every result is open")
    demo.expect(
        [c["data"]["sections"] for c in alternatives] == [["LEC 003"]],
        "closed LEC 003 is only a separate watch alternative",
    )

    demo.title("Preferences change the ranking (evening)")
    demo.call("PUT", "/preferences", {"preferred_time": "evening"})
    result = demo.chat_and_run("Find sections of MATH 222")
    demo.cards(result)
    demo.expect(
        result["candidates"][0]["data"]["sections"] == ["LEC 003", "DIS 341"],
        "the 5:30 PM section ranks first",
    )
    demo.call("PUT", "/preferences", {"preferred_time": "any"})

    demo.title("Persistent watch on one lecture, one deduplicated alert")
    result = demo.chat_and_run("Watch CS 577 lecture 001 for an open seat")
    watch = result["watch"]
    demo.expect(watch["title"] == "COMP SCI 577 LEC 001", "scoped to LEC 001, not the course")
    before = len(demo.call("GET", "/alerts"))
    demo.call("POST", f"/watches/{watch['id']}/check")
    demo.expect(len(demo.call("GET", "/alerts")) == before, "no alert while LEC 001 is full")
    demo.call(
        "POST",
        "/dev/fixtures/seats",
        {"term_code": watch["term_code"], "class_number": watch["class_number"], "open_seats": 2},
    )
    demo.say("(fixture) LEC 001 now has 2 open seats")
    checked = demo.call("POST", f"/watches/{watch['id']}/check")
    alerts = demo.call("GET", "/alerts")
    demo.expect(len(alerts) == before + 1, f"one alert: {alerts[0]['title']}")
    demo.expect(checked["status"] == "triggered", "watch is marked triggered")
    demo.call("PATCH", f"/watches/{watch['id']}", {"active": True})
    demo.call("POST", f"/watches/{watch['id']}/check")
    demo.expect(len(demo.call("GET", "/alerts")) == before + 1, "re-checking does not re-alert")
    demo.call("DELETE", f"/watches/{watch['id']}", status=204)

    demo.title("CBTF on the saved local fixture page, with enforced confirmation")
    started = demo.chat_and_run(CBTF_PROMPT)
    demo.expect(
        started["adapter"]["path"] == "/fixtures/prairietest/exam-slots.html",
        "backend asks the extension to read the fixture page",
    )
    html = demo.http.get(started["adapter"]["path"]).text
    slots = parse_exam_slots(html)
    demo.say(f"(adapter) read {len(slots)} sessions from the fixture page")
    task = started["task"]
    ranked = demo.call(
        "POST",
        f"/tasks/{task['id']}/adapter-result",
        {"expected_version": task["version"], "page_state": "expected_page", "candidates": slots},
    )
    demo.say(f"jev>  {ranked['reply']}")
    demo.cards(ranked)
    task, card = ranked["task"], ranked["candidates"][0]
    selected = demo.call(
        "POST",
        f"/tasks/{task['id']}/select",
        {"expected_version": task["version"], "candidate_id": card["id"]},
    )
    task = selected["task"]
    demo.call(
        "POST",
        f"/tasks/{task['id']}/commit",
        {"candidate_id": card["id"], "confirm_token": "not-a-real-token-xxxxxxxx"},
        status=403,
    )
    demo.expect(True, "commit without explicit confirmation -> 403, nothing clicked")
    token = demo.call(
        "POST",
        f"/tasks/{task['id']}/confirm",
        {"expected_version": task["version"], "candidate_id": card["id"], "confirmed": True},
    )["confirm_token"]
    committed = demo.call(
        "POST", f"/tasks/{task['id']}/commit", {"candidate_id": card["id"], "confirm_token": token}
    )
    demo.expect(committed["task"]["status"] == "executing", "confirmed token authorizes once")
    demo.call(
        "POST",
        f"/tasks/{task['id']}/commit",
        {"candidate_id": card["id"], "confirm_token": token},
        status=403,
    )
    demo.expect(True, "reusing the token -> 403 (single use)")
    slot = next(s for s in slots if s["external_id"] == card["data"]["slot_id"])
    done = demo.call(
        "POST",
        f"/tasks/{task['id']}/booking-result",
        {
            "candidate_id": card["id"],
            "outcome": "confirmed",
            "confirmation": confirmation_for(slot),
            "page_text": "Reservation confirmed",
        },
    )
    demo.say(f"jev>  {done['reply']}")
    demo.expect(
        done["task"]["status"] == "done" and done["reservation"] is not None,
        "reservation verified against the confirmed session",
    )
    ics = demo.http.get(done["reservation"]["ics_path"])
    demo.expect(ics.status_code == 200 and "BEGIN:VEVENT" in ics.text, ".ics download works")

    demo.title("Honest handoffs for live actions this build doesn't automate")
    for message in ("Find a UHS appointment for a flu shot", "Find 2 Badgers football tickets vs Ohio State"):
        result = demo.chat_and_run(message)
        demo.expect(
            result["task"]["status"] == "handed_off", f"handed off: {result['handoff']['reason']}"
        )

    demo.call("POST", "/dev/fixtures/reset")
    print("\nAll demo steps passed.")


if __name__ == "__main__":
    main()
