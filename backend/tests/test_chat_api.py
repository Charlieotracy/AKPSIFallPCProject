"""POST /chat over HTTP, with Claude and Jev replaced by scripted fakes."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
from sqlalchemy import select

from app.agent.orchestrator.schemas import CbtfExtraction, CbtfParams, UhsExtraction, UhsParams
from app.api.chat import get_decider, get_llm_client
from app.db.models import TaskEventRow
from app.main import create_app
from tests.chat_fakes import FakeDecider, FakeLLM

MIDTERM_NO_COURSE = CbtfExtraction(kind="book", params=CbtfParams(exam="Midterm"))
COURSE_ANSWER = CbtfExtraction(kind="book", params=CbtfParams(course="CS 354"))


@pytest.fixture
def chat_client(test_settings, engine):
    """chat_client(llm, decider) -> an HTTP client whose /chat uses those fakes."""

    @asynccontextmanager
    async def _make(llm, decider, settings=test_settings):
        app = create_app(settings)
        app.dependency_overrides[get_llm_client] = lambda: llm
        app.dependency_overrides[get_decider] = lambda: decider
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                yield client

    return _make


async def _events(sessionmaker, task_id):
    async with sessionmaker() as s:
        rows = await s.execute(
            select(TaskEventRow)
            .where(TaskEventRow.task_id == uuid.UUID(task_id))
            .order_by(TaskEventRow.version)
        )
        return [(e.from_status, e.to_status, e.reason_code) for e in rows.scalars()]


async def test_without_any_keys_chat_runs_offline(client):
    # No ANTHROPIC_API_KEY and no Jev credentials: offline rules route and extract.
    response = await client.post("/chat", json={"message": "Book my CS 354 midterm"})
    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "task"
    assert body["task"]["module"] == "cbtf"
    assert body["task"]["params"]["course"] == "CS 354"


async def test_new_message_creates_a_ready_task(chat_client, sessionmaker):
    llm = FakeLLM(CbtfExtraction(kind="book", params=CbtfParams(course="CS 354", exam="Midterm")))
    decider = FakeDecider(route=("cbtf", 0.95), ready=(True, 0.9))
    async with chat_client(llm, decider) as client:
        response = await client.post("/chat", json={"message": "Book my CS 354 midterm"})
        listed = (await client.get("/tasks")).json()["items"]

    body = response.json()
    assert response.status_code == 200
    assert body["outcome"] == "task"
    assert body["reply"].startswith("Got it: your CS 354 Midterm at the CBTF.")
    task = body["task"]
    assert (task["module"], task["kind"], task["status"], task["version"]) == (
        "cbtf",
        "book",
        "ready",
        1,
    )
    assert [t["id"] for t in listed] == [task["id"]]
    assert await _events(sessionmaker, task["id"]) == [(None, "ready", "created")]


async def test_follow_up_answer_completes_the_same_task(chat_client, sessionmaker):
    llm = FakeLLM(MIDTERM_NO_COURSE, COURSE_ANSWER)
    decider = FakeDecider(route=("cbtf", 0.95))
    async with chat_client(llm, decider) as client:
        first = (await client.post("/chat", json={"message": "reserve my midterm"})).json()
        task = first["task"]
        second = await client.post(
            "/chat",
            json={"message": "CS 354", "task_id": task["id"], "expected_version": task["version"]},
        )

    assert (first["task"]["status"], first["missing"]) == ("needs_info", ["course"])
    assert first["reply"] == "Which course is the exam for?"
    body = second.json()
    assert second.status_code == 200
    assert body["task"]["id"] == task["id"]
    assert (body["task"]["status"], body["task"]["version"]) == ("ready", 2)
    assert body["task"]["params"]["course"] == "CS 354"
    assert body["task"]["params"]["exam"] == "Midterm"
    assert await _events(sessionmaker, task["id"]) == [
        (None, "needs_info", "created"),
        ("needs_info", "ready", "info_provided"),
    ]


async def test_follow_up_with_a_stale_version_is_409(chat_client, make_task):
    task = await make_task(module="cbtf", kind="book", params={}, initial_status="needs_info")
    async with chat_client(FakeLLM(COURSE_ANSWER), FakeDecider()) as client:
        response = await client.post(
            "/chat", json={"message": "CS 354", "task_id": str(task.id), "expected_version": 3}
        )
    assert response.status_code == 409


async def test_follow_up_on_a_task_that_is_not_waiting_is_409(chat_client, make_task):
    task = await make_task(module="cbtf", kind="book", params={}, initial_status="ready")
    async with chat_client(FakeLLM(COURSE_ANSWER), FakeDecider()) as client:
        response = await client.post(
            "/chat", json={"message": "CS 354", "task_id": str(task.id), "expected_version": 1}
        )
    assert response.status_code == 409


async def test_follow_up_on_another_users_task_is_404(chat_client, make_task):
    task = await make_task(user_id="other-user", params={}, initial_status="needs_info")
    async with chat_client(FakeLLM(COURSE_ANSWER), FakeDecider()) as client:
        response = await client.post(
            "/chat", json={"message": "CS 354", "task_id": str(task.id), "expected_version": 1}
        )
    assert response.status_code == 404


async def test_follow_up_rephrase_leaves_the_task_alone(chat_client, make_task):
    task = await make_task(module="cbtf", kind="book", params={}, initial_status="needs_info")
    async with chat_client(FakeLLM(None), FakeDecider()) as client:
        response = await client.post(
            "/chat", json={"message": "??", "task_id": str(task.id), "expected_version": 1}
        )
    body = response.json()
    assert body["outcome"] == "rephrase"
    assert (body["task"]["status"], body["task"]["version"]) == ("needs_info", 1)


async def test_claude_outage_is_503_and_writes_nothing(chat_client):
    import anthropic

    outage = anthropic.APIConnectionError(
        request=httpx.Request("POST", "https://api.anthropic.com")
    )
    async with chat_client(FakeLLM(outage), FakeDecider(route=("cbtf", 0.95))) as client:
        response = await client.post("/chat", json={"message": "Book my CS 354 midterm"})
        listed = (await client.get("/tasks")).json()["items"]
    assert response.status_code == 503
    assert listed == []


async def test_unsure_route_creates_no_task_and_offers_choices(chat_client):
    async with chat_client(FakeLLM(), FakeDecider(route=("cbtf", 0.3))) as client:
        response = await client.post("/chat", json={"message": "thursday after 2"})
        listed = (await client.get("/tasks")).json()["items"]
    body = response.json()
    assert (body["outcome"], body["task"]) == ("clarify_module", None)
    assert body["choices"] == ["courses", "uhs", "cbtf", "tickets"]
    assert listed == []


async def test_resending_with_a_module_skips_routing(chat_client):
    decider = FakeDecider(ready=(True, 0.9))
    llm = FakeLLM(CbtfExtraction(kind="book", params=CbtfParams(course="CS 354")))
    async with chat_client(llm, decider) as client:
        response = await client.post(
            "/chat", json={"message": "thursday after 2", "module": "cbtf"}
        )
    assert response.json()["task"]["module"] == "cbtf"
    assert decider.asked() == ["ready"]


async def test_uhs_message_text_is_not_stored(chat_client):
    llm = FakeLLM(UhsExtraction(kind="search", params=UhsParams(category="primary_care")))
    decider = FakeDecider(route=("uhs", 0.95), ready=(True, 0.9))
    async with chat_client(llm, decider) as client:
        body = (
            await client.post("/chat", json={"message": "sore throat and a fever, UHS asap"})
        ).json()
        stored = (await client.get(f"/tasks/{body['task']['id']}")).json()
    assert stored["params"] == {"category": "primary_care", "earliest": None, "latest": None}
    assert "throat" not in str(stored) and "throat" not in body["reply"]


@pytest.mark.parametrize(
    "payload",
    [
        {"message": ""},
        {"message": "x" * 2001},
        {"message": "CS 354", "task_id": str(uuid.uuid4())},
        {"message": "CS 354", "expected_version": 1},
        {
            "message": "CS 354",
            "task_id": str(uuid.uuid4()),
            "expected_version": 1,
            "module": "cbtf",
        },
        {"message": "hi", "module": "parking"},
        {"message": "hi", "extra": True},
    ],
)
async def test_bad_requests_are_422(chat_client, payload):
    async with chat_client(FakeLLM(), FakeDecider()) as client:
        response = await client.post("/chat", json=payload)
    assert response.status_code == 422


async def test_without_identity_chat_is_401(chat_client, database_url):
    from app.config import Settings

    settings = Settings(_env_file=None, app_env="test", database_url=database_url)
    async with chat_client(FakeLLM(), FakeDecider(), settings=settings) as client:
        response = await client.post("/chat", json={"message": "Book my CS 354 midterm"})
    assert response.status_code == 401


async def test_create_app_with_a_key_builds_a_client(database_url):
    from app.config import Settings

    settings = Settings(
        _env_file=None,
        app_env="test",
        dev_identity_enabled=True,
        database_url=database_url,
        anthropic_api_key="sk-ant-test",
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        assert app.state.llm_client is not None
    assert "sk-ant-test" not in repr(settings)
