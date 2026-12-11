"""
Fire N requests AT THE SAME TIME at the gateway and count the results.
Used to prove rate limits and budgets hold under concurrency.

Run from the backend folder (gateway must be running):
    $env:MODELFLOW_API_KEY="mf_live_..."      (once per terminal session)
    python -m scripts.burst 10                -> 10 concurrent requests
    python -m scripts.burst 20 50             -> 20 concurrent, max_tokens=50
"""
import asyncio
import getpass
import os
import sys
from collections import Counter

import httpx

URL = "http://localhost:8000/v1/chat/completions"


async def one(client: httpx.AsyncClient, key: str, max_tokens: int) -> httpx.Response:
    return await client.post(
        URL,
        headers={"Authorization": f"Bearer {key}"},
        json={"model": "default", "max_tokens": max_tokens, "messages": [{"role": "user", "content": "hi"}]},
    )


async def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    max_tokens = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    key = os.environ.get("MODELFLOW_API_KEY") or getpass.getpass("ModelFlow API key (hidden): ")
    key = key.strip()

    async with httpx.AsyncClient(timeout=30) as client:
        responses = await asyncio.gather(*[one(client, key, max_tokens) for _ in range(n)])

    print(f"\n{n} concurrent requests ->", dict(Counter(r.status_code for r in responses)))
    for code in sorted({r.status_code for r in responses if r.status_code != 200}):
        sample = next(r for r in responses if r.status_code == code)
        print(f"  {code}: {sample.json()['error']['code']}  Retry-After={sample.headers.get('retry-after')}")


if __name__ == "__main__":
    asyncio.run(main())