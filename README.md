# ModelFlow - Unified LLM Gateway with Intelligent Fallback Routing
**Live demo:** dashboard https://modelflow-nine.vercel.app · API https://modelflow-gateway.onrender.com/docs
(free hosting - the first request after idle can take ~50 s to wake up; demo provider is SIMULATED)

One OpenAI-compatible API in front of **OpenAI, Anthropic and Ollama**, with automatic fallback,
circuit breakers, Redis rate limiting, team budgets, cost tracking, observability and an admin dashboard.

```
apps ──► ModelFlow ──► auth ─► rate limit ─► budget hold ─► route ─► provider (fallback + circuit breaker)
                                                                       ├─ OpenAI
                                                                       ├─ Anthropic
                                                                       ├─ Ollama (local)
                                                                       └─ fake provider (SIMULATED, for outage tests)
```

## Features
- **OpenAI-compatible** `POST /v1/chat/completions`, with and without `stream: true` (SSE)
- **Provider adapters** behind one interface: OpenAI, Anthropic, Ollama, plus a simulated provider
- **Fallback routing** by alias (`default`, `smart`), with error-aware rules: no fallback on 400s, single safe retry on connect errors
- **Circuit breaker** per deployment, shared across instances (Redis, CLOSED → OPEN → HALF-OPEN probe)
- **Rate limiting**: Redis token buckets (requests/min and tokens/min per team), atomic Lua script
- **Team budgets** with reservations, so concurrent requests can't overspend
- **Cost tracking** from real token usage, with prices in `config/providers.yaml` and price history
- **Security**: hashed API keys, encrypted provider keys (write-only), prompts never stored
- **Observability**: Prometheus metrics, Grafana dashboard, OpenTelemetry traces (Jaeger)
- **Admin dashboard** (Next.js + TypeScript + Tailwind): teams, keys, budgets, providers, logs, audit trail
- **32 automated tests** on real Postgres + Redis; GitHub Actions CI

Design decisions and the LiteLLM comparison are in [docs/architecture.md](docs/architecture.md).
Real failures found during development are in [docs/failure-log.md](docs/failure-log.md).

## Run locally (Windows)
Needs: Docker Desktop, Python 3.12 (conda env `modelflow`), Node.js 20+.

```powershell
# one time
copy .env.example .env            # then edit .env: passwords + MASTER_ENCRYPTION_KEY
docker compose up -d              # Postgres (port 5433) + Redis
cd backend
pip install -r requirements-dev.txt
alembic upgrade head
python -m scripts.sync_config     # providers, models, prices, aliases from config/providers.yaml
python -m scripts.seed            # team + API key (printed once)
python -m scripts.create_admin you@example.com
cd ..\frontend
copy .env.example .env.local
npm install
```

Every time, in 3 terminals (`conda activate modelflow` first):

| Window | Command | URL |
|---|---|---|
| 1 | `cd fake-provider` → `uvicorn server:app --port 9000` | http://localhost:9000/docs |
| 2 | `cd backend` → `uvicorn app.main:app --reload --port 8000` | http://localhost:8000/docs |
| 3 | `cd frontend` → `npm run dev` | http://localhost:3000 (dashboard) |

Optional monitoring: `docker compose --profile observability up -d` → Grafana http://localhost:3001,
Prometheus http://localhost:9090, Jaeger http://localhost:16686.

## Call it
```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8000/v1", api_key="mf_live_...")
reply = client.chat.completions.create(model="default", messages=[{"role": "user", "content": "Hello"}])
print(reply.choices[0].message.content)
```
Response headers show what happened: `X-ModelFlow-Deployment`, `X-ModelFlow-Fallback`,
`X-ModelFlow-Attempts`, `X-ModelFlow-Cost-Micros`, `X-RateLimit-Remaining-*`.

## Real providers
1. In `backend/config/providers.yaml`, set `enabled: true`, the exact model ID and the **official** prices.
2. `python -m scripts.sync_config`
3. Add the API key in the dashboard → **Providers** (stored encrypted), or `python -m scripts.set_provider_key openai`.
4. Ollama: install it, `ollama pull llama3.2:1b`, enable `ollama` in the YAML, sync.

## Tests and measurements
```powershell
cd backend
python -m pytest -v                        # 32 tests, uses a separate test database
$env:MODELFLOW_API_KEY="mf_live_..."       # key from a team with 300+ requests/minute
python -m scripts.fallback_demo            # SIMULATED outage walkthrough
python -m scripts.burst 20                 # concurrency check for limits/budgets
python -m scripts.measure                  # writes docs/results.md with YOUR numbers
```
> Results produced with the fake provider are **SIMULATED** and labelled as such. They measure the
> gateway's behaviour (fallback, limits, overhead), not real LLM performance.

## Deploy for free
Render (gateway + fake provider) + Neon (Postgres) + Upstash (Redis) + Vercel (dashboard):
see [docs/DEPLOY.md](docs/DEPLOY.md).

## Project structure
```
backend/
  app/
    api/v1/          chat.py (gateway endpoint, streaming), health.py
    admin/           admin API, auth (bcrypt + JWT)
    providers/       base interface + openai / anthropic / ollama / fake adapters
    execution/       fallback executor
    circuit_breaker/ Redis circuit breaker
    ratelimit/       Redis token bucket
    budget/          budget reservations
    pricing/         cost calculation
    observability/   Prometheus metrics, OpenTelemetry tracing
    db/              SQLAlchemy models, session
  alembic/           database migrations
  config/            providers.yaml (providers, models, prices, aliases)
  scripts/           seed, sync_config, create_admin, set_provider_key, burst, fallback_demo, measure
  tests/             unit + integration tests
fake-provider/       SIMULATED provider (errors, hangs, mid-stream failures on demand)
frontend/            Next.js admin dashboard
infra/               Prometheus + Grafana config
docs/                architecture, failure log, results, deployment
```
