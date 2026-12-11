"""
Measure the gateway and write the numbers to docs/results.md.

Needs: gateway (port 8000) + fake provider (port 9000) running, and in this terminal:
    $env:MODELFLOW_API_KEY="mf_live_..."
Run from the backend folder:   python -m scripts.measure

All numbers come from YOUR machine against the SIMULATED fake provider, so they measure the
gateway's own behaviour (fallback, limits, overhead) - not OpenAI/Anthropic speed.
Use an API key from a team with a high request limit (300+ requests/minute), e.g. create a
"benchmark" team in the dashboard - otherwise the gateway's own rate limiter (correctly!)
rejects part of the test traffic. The script checks this before starting.
Takes about 1 minute.
"""
import asyncio
import os
import platform
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

GATEWAY = os.environ.get("MODELFLOW_URL", "http://localhost:8000")
FAKE = "http://localhost:9000"
KEY = os.environ["MODELFLOW_API_KEY"]
H = {"Authorization": f"Bearer {KEY}"}
BODY = {"model": "default", "max_tokens": 20, "messages": [{"role": "user", "content": "measure"}]}
OUT = Path(__file__).resolve().parents[2] / "docs" / "results.md"


def pct(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    values = sorted(values)
    k = max(0, min(len(values) - 1, round(p / 100 * (len(values) - 1))))
    return values[k]


async def timed(client: httpx.AsyncClient, body=BODY) -> tuple[httpx.Response, float]:
    t = time.perf_counter()
    r = await client.post(f"{GATEWAY}/v1/chat/completions", headers=H, json=body)
    return r, (time.perf_counter() - t) * 1000


async def mode(client, model, m):
    await client.post(f"{FAKE}/control/{model}", json={"mode": m})


async def main() -> None:
    rows: list[tuple[str, str, str]] = []
    async with httpx.AsyncClient(timeout=60) as c:
        await c.post(f"{FAKE}/control/reset")

        # 0. Pre-check: enough rate-limit quota for ~250 test requests?
        probe, _ = await timed(c)
        quota = int(probe.headers.get("x-ratelimit-remaining-requests", "0"))
        if probe.status_code != 200 or quota < 250:
            raise SystemExit(
                f"This key's team has only {quota} requests/minute left (HTTP {probe.status_code}). "
                "Use a key from a team with a limit of 300+ requests/minute (Teams page in the dashboard)."
            )

        # 1. Baseline: sequential requests, everything healthy
        lat, ok = [], 0
        for _ in range(100):
            r, ms = await timed(c)
            ok += r.status_code == 200
            lat.append(ms)
        rows += [("Baseline success rate (100 sequential requests)", f"{ok}%", "all providers healthy"),
                 ("Gateway latency p50 / p95 / p99", f"{pct(lat,50):.1f} / {pct(lat,95):.1f} / {pct(lat,99):.1f} ms",
                  "includes the fake provider (~1-5 ms); excludes real LLM time")]

        # 2. Outage: primary returns 500 -> fallback
        await c.post(f"{FAKE}/control/reset")
        await mode(c, "fake-model-a", "error500")
        results = [await timed(c) for _ in range(100)]
        served = sum(r.status_code == 200 for r, _ in results)
        fallbacks = sum(r.headers.get("x-modelflow-fallback") == "true" for r, _ in results)
        skipped = sum(r.headers.get("x-modelflow-attempts") == "1" for r, _ in results if r.status_code == 200)
        calls_primary = (await c.get(f"{FAKE}/control")).json()["call_counts"].get("fake-model-a", 0)
        rows += [("Fallback success rate (primary down, 100 requests)", f"{served}%", f"{fallbacks} served by fallback"),
                 ("Calls wasted on the broken primary", f"{calls_primary} of 100",
                  f"circuit breaker opened; {skipped} requests skipped it entirely")]

        # Let the primary's circuit close again (cooldown) so the next test really waits for a timeout
        await c.post(f"{FAKE}/control/reset")
        print("Waiting 31 s for the circuit-breaker cooldown...")
        await asyncio.sleep(31)
        await timed(c)  # the probe request closes the circuit

        # 3. Timeout: primary hangs
        await mode(c, "fake-model-a", "hang")
        t_results = [await timed(c) for _ in range(3)]
        rows.append(("Primary hangs -> served after timeout + fallback",
                     f"{sum(r.status_code == 200 for r, _ in t_results)}/3 succeeded",
                     f"avg {statistics.mean(ms for _, ms in t_results)/1000:.1f} s (= deployment timeout)"))

        # 4. Both down
        await mode(c, "fake-model-b", "error503")
        r, _ = await timed(c)
        rows.append(("All providers down", f"HTTP {r.status_code}", r.json().get("error", {}).get("code", "")))
        await c.post(f"{FAKE}/control/reset")

        # 5. Rate-limit accuracy: fire far more requests than the remaining quota, all at once.
        # Expected allowed = quota left + tokens that refilled while the burst was running.
        probe, _ = await timed(c)
        remaining = int(probe.headers.get("x-ratelimit-remaining-requests", "0"))
        rpm = int(probe.headers.get("x-ratelimit-limit-requests", "0"))
        t0 = time.perf_counter()
        burst = await asyncio.gather(*[timed(c) for _ in range(remaining + 50)])
        duration = time.perf_counter() - t0
        allowed = sum(r.status_code == 200 for r, _ in burst)
        limited = sum(r.status_code == 429 for r, _ in burst)
        max_expected = remaining + int(rpm / 60 * duration) + 1
        verdict = "OK - never exceeded" if allowed <= max_expected else "OVER LIMIT"
        rows.append(("Rate-limit accuracy (concurrent burst)",
                     f"{allowed} allowed, max possible {max_expected}: {verdict}",
                     f"{remaining} left + refill during {duration:.1f}s burst; {limited} rejected with 429"))

        # 6. Streaming time-to-first-token
        ttft = []
        for _ in range(10):
            t = time.perf_counter()
            first = None
            async with c.stream("POST", f"{GATEWAY}/v1/chat/completions", headers=H, json=BODY | {"stream": True}) as s:
                async for line in s.aiter_lines():  # read the whole stream, note when text first arrived
                    if first is None and '"content"' in line:
                        first = (time.perf_counter() - t) * 1000
            if first is not None:
                ttft.append(first)
        rows.append(("Streaming time-to-first-token p50", f"{pct(ttft, 50):.1f} ms", f"{len(ttft)}/10 streams delivered text"))

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    table = "\n".join(f"| {a} | {b} | {c} |" for a, b, c in rows)
    md = f"""# Measured results

> **SIMULATED provider.** Measured on {stamp} on `{platform.system()} {platform.release()}`, Python {platform.python_version()},
> against `fake-provider` (not OpenAI/Anthropic). These numbers show the gateway's own behaviour:
> fallback, circuit breaking, limits and overhead. Re-run with `python -m scripts.measure`.

| Measurement | Result | Notes |
|---|---|---|
{table}
"""
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(md, encoding="utf-8")
    print(md)
    print(f"Written to {OUT}")


if __name__ == "__main__":
    asyncio.run(main())
