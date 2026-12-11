"""
Integration tests: real Postgres + Redis, SIMULATED provider (fake-provider) over real HTTP.
Covers the scenarios from the project brief: outages, fallback, circuit breaker, timeouts,
budget exhaustion, rate limits under concurrency, invalid keys, streaming.
"""
import asyncio
import json

import pytest
from sqlalchemy import func, select, update

from tests.conftest import chat_body, provider_calls, set_mode

pytestmark = pytest.mark.integration


def auth(world):
    return {"Authorization": f"Bearer {world['api_key']}"}


async def latest_log():
    from app.db.models import RequestLog
    from app.db.session import SessionLocal
    from sqlalchemy.orm import selectinload

    async with SessionLocal() as db:
        return await db.scalar(select(RequestLog).options(selectinload(RequestLog.attempts))
                               .order_by(RequestLog.created_at.desc()).limit(1))


# ---------------- authentication ----------------
async def test_missing_and_invalid_api_keys(world, client):
    r = await client.post("/v1/chat/completions", json=chat_body())
    assert r.status_code == 401 and r.json()["error"]["code"] == "missing_api_key"
    r = await client.post("/v1/chat/completions", json=chat_body(), headers={"Authorization": "Bearer mf_live_nope"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_api_key"


async def test_validation_error_does_not_echo_the_prompt(world, client):
    body = {"model": "default", "messages": [{"role": "robot", "content": "TOP-SECRET-PROMPT"}]}
    r = await client.post("/v1/chat/completions", json=body, headers=auth(world))
    assert r.status_code == 400 and "TOP-SECRET-PROMPT" not in r.text


# ---------------- happy path + cost tracking ----------------
async def test_success_records_tokens_and_cost(world, client):
    r = await client.post("/v1/chat/completions", json=chat_body(), headers=auth(world))
    assert r.status_code == 200
    assert r.headers["x-modelflow-deployment"] == "fake-primary"
    assert r.headers["x-modelflow-fallback"] == "false"
    usage = r.json()["usage"]
    log = await latest_log()
    # fake-primary: $1 in / $2 out per 1M tokens -> 2 input + 12 output = 26 micro-dollars
    assert (log.input_tokens, log.output_tokens, log.cost_micros) == (usage["prompt_tokens"], usage["completion_tokens"], 26)


async def test_prompt_text_is_never_stored(world, client):
    from app.db.models import RequestLog
    from app.db.session import SessionLocal

    await client.post("/v1/chat/completions", json=chat_body(messages=[{"role": "user", "content": "SECRET-123"}]),
                      headers=auth(world))
    async with SessionLocal() as db:
        rows = (await db.execute(select(RequestLog))).scalars().all()
    assert rows and all("SECRET-123" not in str(vars(r)) for r in rows)


# ---------------- fallback + circuit breaker ----------------
async def test_fallback_when_primary_returns_500(world, client):
    set_mode("fake-model-a", "error500")
    r = await client.post("/v1/chat/completions", json=chat_body(), headers=auth(world))
    assert r.status_code == 200
    assert r.headers["x-modelflow-deployment"] == "fake-secondary"
    assert r.headers["x-modelflow-fallback"] == "true"
    log = await latest_log()
    assert log.fallback_used and log.attempt_count == 2
    assert sorted(a.outcome for a in log.attempts) == ["error", "success"]


async def test_bad_request_does_not_fall_back(world, client):
    set_mode("fake-model-a", "error400")
    r = await client.post("/v1/chat/completions", json=chat_body(), headers=auth(world))
    assert r.status_code == 400 and r.json()["error"]["code"] == "provider_rejected_request"
    assert "fake-model-b" not in provider_calls()  # no money wasted on the second provider


async def test_timeout_then_fallback(world, client):
    set_mode("fake-model-a", "hang")  # deployment timeout is 1 s in tests
    r = await client.post("/v1/chat/completions", json=chat_body(), headers=auth(world))
    assert r.status_code == 200 and r.headers["x-modelflow-deployment"] == "fake-secondary"
    log = await latest_log()
    assert any(a.error_class == "timeout" for a in log.attempts)


async def test_all_providers_down_returns_502(world, client):
    set_mode("fake-model-a", "error503")
    set_mode("fake-model-b", "error503")
    r = await client.post("/v1/chat/completions", json=chat_body(), headers=auth(world))
    assert r.status_code == 502 and r.json()["error"]["code"] == "all_providers_failed"


async def test_circuit_opens_skips_and_recovers(world, client):
    from app.circuit_breaker.breaker import get_state

    set_mode("fake-model-a", "error500")
    for _ in range(5):
        await client.post("/v1/chat/completions", json=chat_body(), headers=auth(world))
    assert await get_state(world["primary_id"]) == "open"
    calls_before = provider_calls()["fake-model-a"]

    r = await client.post("/v1/chat/completions", json=chat_body(), headers=auth(world))
    assert r.status_code == 200 and r.headers["x-modelflow-attempts"] == "1"
    assert provider_calls()["fake-model-a"] == calls_before  # primary was skipped, not called

    set_mode("fake-model-a", "ok")
    await asyncio.sleep(1.2)  # cooldown is 1 s in tests
    r = await client.post("/v1/chat/completions", json=chat_body(), headers=auth(world))
    assert r.headers["x-modelflow-deployment"] == "fake-primary"  # the probe succeeded
    assert await get_state(world["primary_id"]) == "closed"


# ---------------- rate limiting ----------------
async def test_rate_limit_is_exact_under_concurrency(world, client):
    from app.db.models import Team
    from app.db.session import SessionLocal

    async with SessionLocal() as db:
        await db.execute(update(Team).where(Team.id == world["team_id"]).values(rpm_limit=5))
        await db.commit()

    results = await asyncio.gather(*[
        client.post("/v1/chat/completions", json=chat_body(), headers=auth(world)) for _ in range(15)
    ])
    codes = sorted(r.status_code for r in results)
    assert codes.count(200) == 5 and codes.count(429) == 10
    assert all(int(r.headers["retry-after"]) >= 1 for r in results if r.status_code == 429)


async def test_redis_outage_fails_closed(world, client, monkeypatch):
    from redis.exceptions import ConnectionError as RedisConnectionError

    import app.api.v1.chat as chat

    async def broken(*args, **kwargs):
        raise RedisConnectionError("simulated outage")

    monkeypatch.setattr(chat, "check_rate_limit", broken)
    r = await client.post("/v1/chat/completions", json=chat_body(), headers=auth(world))
    assert r.status_code == 503 and r.json()["error"]["code"] == "dependency_unavailable"


# ---------------- budgets ----------------
async def test_budget_is_never_overspent_under_concurrency(world, client):
    from app.core.redis import redis_client
    from app.db.models import RequestLog, TeamBudget
    from app.db.session import SessionLocal

    limit = 1_000  # $0.001; worst-case hold per request is ~44 micro-dollars
    async with SessionLocal() as db:
        await db.execute(update(TeamBudget).where(TeamBudget.team_id == world["team_id"]).values(limit_micros=limit))
        await db.commit()

    results = await asyncio.gather(*[
        client.post("/v1/chat/completions", json=chat_body(), headers=auth(world)) for _ in range(40)
    ])
    codes = [r.status_code for r in results]
    assert 402 in codes and 200 in codes

    async with SessionLocal() as db:
        spent = await db.scalar(select(func.sum(RequestLog.cost_micros)))
    assert spent <= limit
    redis_spent = int(await redis_client.get(next(k for k in await redis_client.keys("budget:*:spent"))))
    assert redis_spent == spent  # Redis and Postgres agree exactly
    assert not await redis_client.keys("budget:*:holds")  # every hold was released


async def test_exhausted_budget_rejects_with_402(world, client):
    from app.db.models import TeamBudget
    from app.db.session import SessionLocal

    async with SessionLocal() as db:
        await db.execute(update(TeamBudget).where(TeamBudget.team_id == world["team_id"]).values(limit_micros=0))
        await db.commit()
    r = await client.post("/v1/chat/completions", json=chat_body(), headers=auth(world))
    assert r.status_code == 402 and r.json()["error"]["code"] == "budget_exceeded"
    assert provider_calls() == {}  # rejected BEFORE any provider was called


# ---------------- streaming ----------------
async def _read_stream(client, world, **overrides):
    text, events = "", []
    async with client.stream("POST", "/v1/chat/completions", json=chat_body(stream=True, **overrides),
                             headers=auth(world)) as r:
        if r.status_code != 200:
            return r.status_code, None, text, [await r.aread()]
        async for line in r.aiter_lines():
            if not line.startswith("data: "):
                continue
            data = line[6:]
            if data == "[DONE]":
                events.append("DONE")
                continue
            obj = json.loads(data)
            if "error" in obj:
                events.append("error:" + obj["error"]["code"])
            elif obj.get("usage"):
                events.append("usage")
            elif obj["choices"]:
                text += obj["choices"][0]["delta"].get("content", "")
        return r.status_code, r.headers.get("x-modelflow-deployment"), text, events


async def test_streaming_with_fallback_before_first_chunk(world, client):
    set_mode("fake-model-a", "error500")
    status, served_by, text, events = await _read_stream(client, world)
    assert status == 200 and served_by == "fake-secondary"
    assert "Hello" in text and events[-2:] == ["usage", "DONE"]
    log = await latest_log()
    assert log.status == "success" and log.fallback_used and log.cost_micros > 0


async def test_stream_failing_midway_is_reported_and_billed(world, client):
    set_mode("fake-model-a", "midstream_fail")
    status, served_by, text, events = await _read_stream(client, world)
    assert status == 200 and served_by == "fake-primary"
    assert "error:stream_interrupted" in events and text  # partial text was delivered
    log = await latest_log()
    assert log.error_code == "stream_interrupted" and log.output_tokens > 0  # billed for what was generated


# ---------------- admin API ----------------
async def test_admin_flow_create_team_key_and_revoke(world, client):
    from app.admin.security import hash_password
    from app.db.models import AdminUser
    from app.db.session import SessionLocal

    async with SessionLocal() as db:
        db.add(AdminUser(email="admin@test.dev", password_hash=hash_password("correct-horse-1")))
        await db.commit()

    bad = await client.post("/admin/auth/login", json={"email": "admin@test.dev", "password": "wrong"})
    assert bad.status_code == 401
    token = (await client.post("/admin/auth/login", json={"email": "admin@test.dev", "password": "correct-horse-1"})).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert (await client.get("/admin/teams")).status_code == 401

    team = (await client.post("/admin/teams", headers=h, json={"name": "new-team", "monthly_budget_usd": 2})).json()
    created = (await client.post(f"/admin/teams/{team['id']}/keys", headers=h, json={"name": "k1"})).json()
    new_key = created["api_key"]
    listed = (await client.get(f"/admin/teams/{team['id']}/keys", headers=h)).json()["keys"]
    assert new_key not in json.dumps(listed)  # raw key is only returned once

    ok = await client.post("/v1/chat/completions", json=chat_body(), headers={"Authorization": f"Bearer {new_key}"})
    assert ok.status_code == 200
    await client.post(f"/admin/keys/{created['id']}/revoke", headers=h)
    revoked = await client.post("/v1/chat/completions", json=chat_body(), headers={"Authorization": f"Bearer {new_key}"})
    assert revoked.status_code == 401

    actions = [e["action"] for e in (await client.get("/admin/audit", headers=h)).json()["entries"]]
    assert {"team.create", "key.create", "key.revoke"} <= set(actions)


async def test_provider_key_is_write_only(world, client):
    from app.admin.security import hash_password
    from app.db.models import AdminUser
    from app.db.session import SessionLocal

    async with SessionLocal() as db:
        db.add(AdminUser(email="ops@test.dev", password_hash=hash_password("correct-horse-2")))
        await db.commit()
    token = (await client.post("/admin/auth/login", json={"email": "ops@test.dev", "password": "correct-horse-2"})).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    secret = "sk-test-THIS-MUST-NEVER-COME-BACK-1234"
    r = await client.put("/admin/providers/fake/key", headers=h, json={"api_key": secret})
    assert r.json()["api_key_hint"] == "...1234"
    everything = (await client.get("/admin/providers", headers=h)).text + (await client.get("/admin/audit", headers=h)).text
    assert secret not in everything and "THIS-MUST-NEVER" not in everything
