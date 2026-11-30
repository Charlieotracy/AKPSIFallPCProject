"""Bearer auth, offline-vs-Jev decider selection, /status, and prod-only route gating."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select

from app.agent.jev.client import OPENROUTER_URL
from app.agent.offline import OfflineDecider
from app.config import Settings
from app.db.models import ApiTokenRow
from app.services.auth import create_api_token, hash_token


async def _token(sessionmaker, user_id: str) -> str:
    async with sessionmaker() as s, s.begin():
        return await create_api_token(s, user_id=user_id, label="test")


async def test_bearer_token_identifies_the_user(client, sessionmaker, make_task):
    token = await _token(sessionmaker, "alice")
    await make_task(user_id="alice")
    await make_task(user_id="dev-user")
    response = await client.get("/tasks", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1
    status = await client.get("/status", headers={"Authorization": f"Bearer {token}"})
    assert status.json()["user"] == "alice"


async def test_only_the_hash_is_stored(sessionmaker):
    token = await _token(sessionmaker, "alice")
    async with sessionmaker() as s:
        hashes = (await s.execute(select(ApiTokenRow.token_hash))).scalars().all()
    assert hashes == [hash_token(token)] and token not in hashes


@pytest.mark.parametrize("header", ["Bearer jevuw_nope", "Bearer ", "Basic abc", "Bearer x"])
async def test_bad_tokens_are_401_even_with_dev_identity(client, header):
    response = await client.get("/tasks", headers={"Authorization": header})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


async def test_other_users_task_is_404_with_a_token(client, sessionmaker, make_task):
    token = await _token(sessionmaker, "mallory")
    task = await make_task(user_id="alice")
    response = await client.post(
        f"/tasks/{task.id}/run",
        json={"expected_version": 1},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 404


async def test_revoked_token_is_rejected(client, sessionmaker):
    from app.services.auth import revoke_api_tokens

    token = await _token(sessionmaker, "alice")
    async with sessionmaker() as s, s.begin():
        assert await revoke_api_tokens(s, user_id="alice") == 1
    response = await client.get("/tasks", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_prod_requires_a_token_and_hides_fixture_routes(
    make_client, database_url, engine, sessionmaker
):
    settings = Settings(
        _env_file=None, app_env="prod", database_url=database_url, watcher_enabled=False
    )
    token = await _token(sessionmaker, "alice")
    async with make_client(settings) as client:
        assert (await client.get("/tasks")).status_code == 401
        ok = await client.get("/tasks", headers={"Authorization": f"Bearer {token}"})
        assert ok.status_code == 200
        assert (await client.get("/fixtures/prairietest/exam-slots.html")).status_code == 404
        seats = await client.post(
            "/dev/fixtures/seats",
            json={"term_code": "1274", "class_number": 40119, "open_seats": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert seats.status_code == 404
        assert (await client.get("/health")).json() == {"status": "ok"}


async def test_without_credentials_everything_stays_offline(client, monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("offline mode must not call the network")

    monkeypatch.setattr(httpx, "post", no_network)
    status = (await client.get("/status")).json()
    assert status["extraction"] == "offline_rules"
    assert status["decisions"] == "offline_rules"
    body = (await client.post("/chat", json={"message": "Find open sections of CS 354"})).json()
    assert body["task"]["status"] == "ready"
    run = await client.post(
        f"/tasks/{body['task']['id']}/run", json={"expected_version": body["task"]["version"]}
    )
    assert all(c["data"]["fit_source"] == "rules" for c in run.json()["candidates"])


async def test_jev_credentials_route_chat_and_ranking_through_jev(
    make_client, database_url, engine, monkeypatch
):
    calls: list[list[str]] = []

    def send(url, *, json, headers, timeout):
        assert url == OPENROUTER_URL
        names = list(json["questions"])
        calls.append(names)
        answers = {}
        for name in names:
            if name == "route":
                answers[name] = {"type": "choice", "choice": "courses", "confidence": 0.97}
            elif name == "ready":
                answers[name] = {"type": "noul", "noul": 0.95}
            elif name.startswith("fit_"):
                # Jev prefers the second candidate strongly.
                score = 4 if name == "fit_2" else 0
                answers[name] = {"type": "score", "score": score, "confidence": 0.9}
        return httpx.Response(200, json={"answers": answers, "usage": {"cost": 0.0}})

    monkeypatch.setattr(httpx, "post", send)
    settings = Settings(
        _env_file=None,
        app_env="test",
        dev_identity_enabled=True,
        database_url=database_url,
        watcher_enabled=False,
        openrouter_api_key="unit-test",
    )
    async with make_client(settings) as client:
        assert not isinstance(client._transport.app.state.decider, OfflineDecider)
        status = (await client.get("/status")).json()
        assert status == {**status, "extraction": "offline_rules", "decisions": "jev"}
        body = (await client.post("/chat", json={"message": "Find open sections of CS 354"})).json()
        assert body["task"]["status"] == "ready"
        assert calls[:2] == [["route"], ["ready"]]  # offline extraction, Jev decisions
        run = (
            await client.post(
                f"/tasks/{body['task']['id']}/run",
                json={"expected_version": body["task"]["version"]},
            )
        ).json()
    assert calls[2] == ["fit_1", "fit_2", "fit_3"]
    cards = run["candidates"]
    assert all(c["data"]["fit_source"] == "rules+jev" for c in cards)
    # Jev's preference reorders within open results; the closed section stays an alternative.
    results = [c for c in cards if c["data"]["group"] == "result"]
    assert results[0]["data"]["sections"] == ["LEC 002"]
    assert cards[-1]["data"]["group"] == "alternative"


async def test_jev_outage_falls_back_without_failing_chat(
    make_client, database_url, engine, monkeypatch
):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(503))
    monkeypatch.setattr("time.sleep", lambda s: None)
    settings = Settings(
        _env_file=None,
        app_env="test",
        dev_identity_enabled=True,
        database_url=database_url,
        watcher_enabled=False,
        openrouter_api_key="unit-test",
    )
    async with make_client(settings) as client:
        body = await client.post("/chat", json={"message": "Find open sections of CS 354"})
    # The heuristic fallback is unsure about routing, so the user is asked to pick a module.
    assert body.status_code == 200
    assert body.json()["outcome"] in ("clarify_module", "task")
