"""
Test setup.

Integration tests use REAL Postgres and Redis (the same ones from docker compose), but a
SEPARATE database ("modelflow_test") and Redis database number 15, so your dev data is untouched.
The fake provider runs as a real HTTP server on port 9100 inside the test process.

Override with env vars TEST_DATABASE_URL / TEST_REDIS_URL if needed.
"""
import asyncio
import importlib.util
import os
import threading
import time
from pathlib import Path

# ---- point the app at the TEST database/redis BEFORE any app module is imported ----
ROOT = Path(__file__).resolve().parents[2]


def _read_env_file() -> dict:
    env = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


_dev = _read_env_file()
_dev_db = os.environ.get("DATABASE_URL") or _dev.get("DATABASE_URL", "postgresql+asyncpg://modelflow:modelflow_dev_pw@localhost:5433/modelflow")
TEST_DB_URL = os.environ.get("TEST_DATABASE_URL") or _dev_db.rsplit("/", 1)[0] + "/modelflow_test"
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL") or (os.environ.get("REDIS_URL") or _dev.get("REDIS_URL", "redis://localhost:6379/0")).rsplit("/", 1)[0] + "/15"

os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["REDIS_URL"] = TEST_REDIS_URL
os.environ.setdefault("MASTER_ENCRYPTION_KEY", "kZ0w0nN8l8kA3tq4m2v5x9y1z3b6c8d0e2f4g6h8i0k=")
os.environ["CB_COOLDOWN_S"] = "1"  # fast circuit-breaker tests
os.environ["OTEL_ENABLED"] = "false"
os.environ["LOG_LEVEL"] = "WARNING"

import httpx  # noqa: E402
import pytest  # noqa: E402
import uvicorn  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

FAKE_PORT = 9100
FAKE_URL = f"http://127.0.0.1:{FAKE_PORT}"


def _load_fake_provider():
    spec = importlib.util.spec_from_file_location("fake_server", ROOT / "fake-provider" / "server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fake = _load_fake_provider()


@pytest.fixture(scope="session", autouse=True)
def fake_provider_server():
    """Run the SIMULATED provider as a real HTTP server for the whole test session."""
    config = uvicorn.Config(fake.app, host="127.0.0.1", port=FAKE_PORT, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)
    yield
    server.should_exit = True


async def _ensure_test_database():
    admin_url = TEST_DB_URL.rsplit("/", 1)[0] + "/postgres"
    eng = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    name = TEST_DB_URL.rsplit("/", 1)[1].split("?")[0]
    async with eng.connect() as conn:
        exists = await conn.scalar(text("select 1 from pg_database where datname = :n"), {"n": name})
        if not exists:
            await conn.execute(text(f'create database "{name}"'))
    await eng.dispose()


@pytest.fixture(scope="session")
async def schema():
    """Fresh tables once per test session."""
    await _ensure_test_database()
    from app.db.models import Base
    from app.db.session import engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest.fixture
async def world(schema):
    """Clean data + one team, one API key, fake provider with 2 deployments and alias 'default'."""
    from app.core.redis import redis_client
    from app.core.security import generate_api_key
    from app.db.models import (ApiKey, ModelDeployment, ModelPricing, Provider, RoutingPolicy,
                               RoutingPolicyTarget, Team, TeamBudget)
    from app.db.session import SessionLocal, engine
    from datetime import datetime, timezone

    async with engine.begin() as conn:
        tables = "audit_logs, admin_users, request_attempts, request_logs, routing_policy_targets, routing_policies, " \
                 "model_pricing, provider_credentials, model_deployments, providers, api_keys, team_budgets, teams"
        await conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    await redis_client.flushdb()
    httpx.post(f"{FAKE_URL}/control/reset")

    raw, prefix, key_hash = generate_api_key()
    async with SessionLocal() as db:
        team = Team(name="test-team", rpm_limit=1000, tpm_limit=1_000_000)
        team.budget = TeamBudget(limit_micros=10_000_000)  # $10
        team.api_keys.append(ApiKey(name="test", key_prefix=prefix, key_hash=key_hash))
        prov = Provider(name="fake", base_url=FAKE_URL)
        primary = ModelDeployment(name="fake-primary", provider=prov, provider_model="fake-model-a", timeout_ms=1000)
        secondary = ModelDeployment(name="fake-secondary", provider=prov, provider_model="fake-model-b", timeout_ms=1000)
        db.add_all([team, prov, primary, secondary])
        await db.flush()
        now = datetime(2020, 1, 1, tzinfo=timezone.utc)
        db.add_all([
            ModelPricing(deployment_id=primary.id, input_per_mtok_micros=1_000_000, output_per_mtok_micros=2_000_000, effective_from=now),
            ModelPricing(deployment_id=secondary.id, input_per_mtok_micros=500_000, output_per_mtok_micros=1_000_000, effective_from=now),
        ])
        policy = RoutingPolicy(alias="default", max_attempts=3)
        db.add(policy)
        await db.flush()
        db.add_all([RoutingPolicyTarget(policy_id=policy.id, deployment_id=primary.id, order_index=0),
                    RoutingPolicyTarget(policy_id=policy.id, deployment_id=secondary.id, order_index=1)])
        await db.commit()
        ids = {"team_id": team.id, "primary_id": primary.id, "secondary_id": secondary.id}
    return {"api_key": raw, **ids}


@pytest.fixture
async def client():
    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway", timeout=30) as c:
        yield c


def set_mode(model: str, mode: str) -> None:
    httpx.post(f"{FAKE_URL}/control/{model}", json={"mode": mode})


def provider_calls() -> dict:
    return httpx.get(f"{FAKE_URL}/control").json()["call_counts"]


def chat_body(**overrides) -> dict:
    return {"model": "default", "max_tokens": 20, "messages": [{"role": "user", "content": "hello there"}]} | overrides
