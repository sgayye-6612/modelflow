"""
SIMULATED outage scenarios against the fake provider - proves fallback + circuit breaker.
Needs: fake provider (port 9000) + gateway (port 8000) running, and
       $env:MODELFLOW_API_KEY="mf_live_..."  set in this terminal.

Run from the backend folder:   python -m scripts.fallback_demo
Takes about 40 seconds (it waits for the circuit-breaker cooldown).
"""
import os
import time

import httpx

GATEWAY = "http://localhost:8000"
FAKE = "http://localhost:9000"
KEY = os.environ["MODELFLOW_API_KEY"]
HEADERS = {"Authorization": f"Bearer {KEY}"}


def set_mode(model: str, mode: str) -> None:
    httpx.post(f"{FAKE}/control/{model}", json={"mode": mode})


def call() -> str:
    t = time.time()
    r = httpx.post(
        f"{GATEWAY}/v1/chat/completions", headers=HEADERS, timeout=60,
        json={"model": "default", "max_tokens": 20, "messages": [{"role": "user", "content": "hi"}]},
    )
    err = r.json().get("error", {}).get("code") if r.status_code != 200 else None
    return (f"{r.status_code} served_by={r.headers.get('x-modelflow-deployment')} "
            f"fallback={r.headers.get('x-modelflow-fallback')} attempts={r.headers.get('x-modelflow-attempts')} "
            f"error={err} time={time.time() - t:.1f}s")


def circuits() -> dict:
    data = httpx.get(f"{GATEWAY}/v1/health/providers", headers=HEADERS).json()
    return {d["name"]: d["circuit"] for d in data["deployments"]}


def provider_calls() -> dict:
    return httpx.get(f"{FAKE}/control").json()["call_counts"]


httpx.post(f"{FAKE}/control/reset")
print("\n[1] Normal:                    ", call())

set_mode("fake-model-a", "error500")
print("[2] Primary returns 500 (x6):")
for _ in range(6):
    print("     ", call())
print("     circuits:", circuits(), "| provider calls:", provider_calls())

print("[3] Circuit OPEN, primary skipped:", call())
print("     provider calls:", provider_calls(), " <- fake-model-a did NOT increase")

set_mode("fake-model-a", "ok")
print("[4] Waiting 31 s for cooldown...")
time.sleep(31)
print("     probe request:            ", call())
print("     circuits:", circuits())

set_mode("fake-model-a", "hang")
print("[5] Primary hangs -> timeout -> fallback:", call())

set_mode("fake-model-a", "error400")
print("[6] Bad request -> NO fallback:", call())

set_mode("fake-model-a", "error503")
set_mode("fake-model-b", "error503")
print("[7] Both providers down:        ", call())

httpx.post(f"{FAKE}/control/reset")
print("\nDone - fake provider reset to normal. (All results above are SIMULATED.)")
