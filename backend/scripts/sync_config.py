"""
Make the database match config/providers.yaml.
Run from the backend folder:   python -m scripts.sync_config

Safe to run again and again (idempotent).
When a price changes, the old price row is closed and a new one is added (price history).
"""
import asyncio
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import yaml
from sqlalchemy import delete, select

from app.db.models import (
    ModelDeployment,
    ModelPricing,
    Provider,
    RoutingPolicy,
    RoutingPolicyTarget,
)
from app.db.session import SessionLocal, engine

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "providers.yaml"


_ENV_PATTERN = re.compile(r"\$\{([A-Z0-9_]+)(?::-([^}]*))?\}")


def expand_env(text: str) -> str:
    """Replace ${VAR} / ${VAR:-default} in the YAML with environment variables (e.g. URLs per environment)."""
    return _ENV_PATTERN.sub(lambda m: os.environ.get(m.group(1), m.group(2) or ""), text)


def usd_to_micros(value: float) -> int:
    return round(float(value) * 1_000_000)


async def sync() -> None:
    config = yaml.safe_load(expand_env(CONFIG_PATH.read_text(encoding="utf-8")))
    now = datetime.now(timezone.utc)
    active_deployments: dict[str, ModelDeployment] = {}

    async with SessionLocal() as db:
        # ---------------- providers + models + prices ----------------
        for p in config["providers"]:
            provider = await db.scalar(select(Provider).where(Provider.name == p["name"]))

            if not p.get("enabled", False):
                if provider:  # existed before -> switch it off
                    provider.enabled = False
                print(f"  - {p['name']}: disabled (skipped)")
                continue

            if provider is None:
                provider = Provider(name=p["name"], base_url=p["base_url"])
                db.add(provider)
            provider.base_url = p["base_url"]
            provider.enabled = True
            await db.flush()

            for m in p["models"]:
                price = m.get("price") or {}
                if price.get("input") is None or price.get("output") is None:
                    raise SystemExit(f"ERROR: model '{m['name']}' has no price in providers.yaml")
                if "PUT-MODEL-ID" in str(m["provider_model"]):
                    raise SystemExit(f"ERROR: model '{m['name']}' still has a placeholder model ID")

                dep = await db.scalar(select(ModelDeployment).where(ModelDeployment.name == m["name"]))
                if dep is None:
                    dep = ModelDeployment(name=m["name"], provider_id=provider.id, provider_model=m["provider_model"])
                    db.add(dep)
                dep.provider_id = provider.id
                dep.provider_model = m["provider_model"]
                dep.timeout_ms = int(m.get("timeout_ms", 30_000))
                dep.max_context_tokens = int(m.get("max_context_tokens", 8192))
                dep.enabled = True
                await db.flush()
                active_deployments[dep.name] = dep

                # price history: only add a row when the price actually changed
                new_in, new_out = usd_to_micros(price["input"]), usd_to_micros(price["output"])
                current = await db.scalar(
                    select(ModelPricing).where(
                        ModelPricing.deployment_id == dep.id, ModelPricing.effective_to.is_(None)
                    )
                )
                if current and (current.input_per_mtok_micros, current.output_per_mtok_micros) == (new_in, new_out):
                    pass
                else:
                    if current:
                        current.effective_to = now
                    db.add(
                        ModelPricing(
                            deployment_id=dep.id,
                            input_per_mtok_micros=new_in,
                            output_per_mtok_micros=new_out,
                            effective_from=now,
                        )
                    )
                print(f"  + {p['name']}/{m['name']} -> {m['provider_model']}  (${price['input']}/${price['output']} per 1M)")

        # ---------------- routing policies ----------------
        for rp in config.get("routing_policies", []):
            policy = await db.scalar(select(RoutingPolicy).where(RoutingPolicy.alias == rp["alias"]))
            if policy is None:
                policy = RoutingPolicy(alias=rp["alias"])
                db.add(policy)
            policy.max_attempts = int(rp.get("max_attempts", 3))
            policy.enabled = True
            await db.flush()

            await db.execute(delete(RoutingPolicyTarget).where(RoutingPolicyTarget.policy_id == policy.id))
            order = 0
            for name in rp["targets"]:
                dep = active_deployments.get(name)
                if dep is None:
                    continue  # provider disabled -> skip this target
                db.add(RoutingPolicyTarget(policy_id=policy.id, deployment_id=dep.id, order_index=order))
                order += 1
            print(f"  > alias '{rp['alias']}': {[n for n in rp['targets'] if n in active_deployments]}")

        await db.commit()
    print("Sync complete.")


async def main() -> None:
    try:
        await sync()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
