"""
Seed the database with starter data.
Run from the backend folder:   python -m scripts.seed

The 'fake' provider and its prices are SIMULATED - used only for outage/fallback tests.
Real providers (Ollama, OpenAI, Anthropic) are added in later phases with verified prices.
"""
import asyncio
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


async def seed() -> None:
    async with SessionLocal() as db:
        if await db.scalar(select(Team).where(Team.name == "team-alpha")):
            print("Seed data already exists - nothing to do.")
            return

        now = datetime.now(timezone.utc)

        # 1. A team with limits and a monthly budget
        team = Team(name="team-alpha", rpm_limit=60, tpm_limit=100_000)
        team.budget = TeamBudget(limit_micros=usd(10.00))  # $10 / month
        db.add(team)

        # 2. An API key for that team
        raw_key, prefix, key_hash = generate_api_key()
        team.api_keys.append(ApiKey(name="dev-key", key_prefix=prefix, key_hash=key_hash))

        # 3. SIMULATED provider with two deployments (for fallback testing)
        fake = Provider(name="fake", base_url="http://localhost:9000")
        primary = ModelDeployment(
            name="fake-primary", provider=fake, provider_model="fake-model-a", timeout_ms=5_000
        )
        secondary = ModelDeployment(
            name="fake-secondary", provider=fake, provider_model="fake-model-b", timeout_ms=5_000
        )
        db.add_all([fake, primary, secondary])
        await db.flush()  # sends INSERTs so the new rows get their IDs

        # 4. SIMULATED prices (not real provider prices)
        for dep, inp, out in [(primary, 1.00, 2.00), (secondary, 0.50, 1.00)]:
            db.add(
                ModelPricing(
                    deployment_id=dep.id,
                    input_per_mtok_micros=usd(inp),
                    output_per_mtok_micros=usd(out),
                    effective_from=now,
                )
            )

        # 5. Routing policy "default": try fake-primary first, fall back to fake-secondary
        policy = RoutingPolicy(alias="default", strategy="priority", max_attempts=3)
        db.add(policy)
        await db.flush()
        db.add_all(
            [
                RoutingPolicyTarget(policy_id=policy.id, deployment_id=primary.id, order_index=0),
                RoutingPolicyTarget(policy_id=policy.id, deployment_id=secondary.id, order_index=1),
            ]
        )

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