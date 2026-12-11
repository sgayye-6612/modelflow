# Architecture and design decisions

## Request flow
```
client ──► auth (hashed API key) ──► validate ──► rate limit (Redis token bucket, Lua)
       ──► budget hold (Redis, worst-case cost) ──► route (alias → ordered deployments)
       ──► execute: circuit breaker check ──► provider adapter ──► fallback on eligible errors
       ──► settle budget with REAL cost ──► log request + every attempt ──► metrics/traces ──► response
```

## Key decisions
| Decision | Why |
|---|---|
| OpenAI-compatible API | Existing OpenAI SDKs work by changing `base_url` only |
| One adapter per provider behind `ProviderAdapter` | The rest of the gateway never sees provider-specific formats or errors |
| Own error classes with `fallback_ok`, `counts_for_breaker`, `request_sent` | Fallback and circuit-breaker rules become data, not scattered `if`s |
| No fallback on 400-type errors | Every provider would reject the same invalid request - each extra try could cost money |
| Retry the same provider only on connect errors | The request never left, so it can't have been billed |
| Budget **reservations** instead of "check then spend" | 50 concurrent requests can't all pass a check and overshoot the budget |
| Holds auto-expire; spend reloads from Postgres if Redis is empty | A crashed instance or a Redis restart can't corrupt budgets |
| Lua scripts for rate limit, budget and breaker | Atomic in Redis, correct across many gateway instances |
| Fail **closed** when Redis is down | Without Redis, limits and budgets can't be enforced |
| Money as integer micro-dollars | No floating-point rounding errors |
| Prices in `config/providers.yaml` + price history table | No hardcoded prices; old requests keep the price they were charged at |
| Prompts/answers never stored or put in metrics/traces | Privacy; only metadata (tokens, cost, latency, status) is kept |
| Provider keys encrypted (Fernet), write-only in the admin API | A database leak alone doesn't expose provider keys |
| Dashboard talks to the backend only from its server side | Admin token in an httpOnly cookie; backend URL never reaches the browser |
| Streaming falls back only before the first chunk | After that the client already has data; later failures end the stream and are billed for what was generated |

## Compared with LiteLLM (studied as a reference, not used)
LiteLLM's proxy covers similar ground: a router that groups deployments under a model name with
fallbacks and temporary "cooldowns" for failing deployments, virtual keys with team budgets stored
in Postgres, Redis for shared limits across instances, and a JSON map of model prices.

ModelFlow deliberately implements these pieces itself to show how they work:
- the circuit breaker is an explicit CLOSED → OPEN → HALF-OPEN state machine with a single probe;
- budgets use reservations so concurrent requests can't overspend;
- fallback eligibility is decided per error class, including "don't retry after a timeout on the same provider";
- every provider attempt is stored, so fallbacks and possible double charges can be audited.
