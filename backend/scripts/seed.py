"""
Seed the database with starter data: a team, an API key and a monthly budget.
Run from the backend folder:   python -m scripts.seed

If the 'fake' provider doesn't exist yet, it is created too (SIMULATED, for outage tests),
with the 'default' alias. Normally `python -m scripts.sync_config` manages providers.
Safe to run more than once.
"""
import asyncio
import os
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.security import generate_api_key
from app.db.models import (
    ApiKey,
    ModelDeployment,
    ModelPricing,
    Provider,
    RoutingPolicy,
    RoutingPolicyTarget,
    Team,
    TeamBudget,
)
from app.db.session import SessionLocal, engine


def usd(amount: float) -> int:
    """Convert dollars to micro-dollars (integer)."""
    return round(amount * 1_000_000)


async def seed_fake_provider(db) -> None:
    if await db.scalar(select(Provider).where(Provider.name == "fake")):
        return
    now = datetime.now(timezone.utc)
    fake = Provider(name="fake", base_url=os.environ.get("FAKE_PROVIDER_URL", "http://localhost:9000"))
    primary = ModelDeployment(name="fake-primary", provider=fake, provider_model="fake-model-a", timeout_ms=5_000)
    secondary = ModelDeployment(name="fake-secondary", provider=fake, provider_model="fake-model-b", timeout_ms=5_000)
    db.add_all([fake, primary, secondary])
    await db.flush()
    for dep, inp, out in [(primary, 1.00, 2.00), (secondary, 0.50, 1.00)]:  # SIMULATED prices
        db.add(ModelPricing(deployment_id=dep.id, input_per_mtok_micros=usd(inp),
                            output_per_mtok_micros=usd(out), effective_from=now))
    if not await db.scalar(select(RoutingPolicy).where(RoutingPolicy.alias == "default")):
        policy = RoutingPolicy(alias="default", strategy="priority", max_attempts=3)
        db.add(policy)
        await db.flush()
        db.add_all([
            RoutingPolicyTarget(policy_id=policy.id, deployment_id=primary.id, order_index=0),
            RoutingPolicyTarget(policy_id=policy.id, deployment_id=secondary.id, order_index=1),
        ])


async def seed() -> None:
    async with SessionLocal() as db:
        await seed_fake_provider(db)

        if await db.scalar(select(Team).where(Team.name == "team-alpha")):
            await db.commit()
            print("Team 'team-alpha' already exists - create more keys in the dashboard.")
            return

        team = Team(name="team-alpha", rpm_limit=60, tpm_limit=100_000)
        team.budget = TeamBudget(limit_micros=usd(10.00))  # $10 / month
        raw_key, prefix, key_hash = generate_api_key()
        team.api_keys.append(ApiKey(name="dev-key", key_prefix=prefix, key_hash=key_hash))
        db.add(team)
        await db.commit()

        print("Seed complete.")
        print("=" * 60)
        print("Your API key (shown ONCE - copy it now):")
        print(raw_key)
        print("=" * 60)


async def main() -> None:
    try:
        await seed()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
