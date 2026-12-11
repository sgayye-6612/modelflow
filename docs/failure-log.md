# Failure log

Real problems found while building and testing ModelFlow, what caused them, and how they were fixed.
Add your own entries in the same format as you find them.

| # | Symptom | Root cause | Fix | Verified by |
|---|---|---|---|---|
| 1 | A provider timeout returned **504** to the client but was stored as **502** in `request_logs` | Status code for the log row was chosen separately from the one returned | Decide the HTTP status once, before logging, and use it for both | Log row and response now match (`test_timeout_then_fallback`) |
| 2 | `POST /control/reset` on the fake provider returned a validation error | The route `/control/{model}` was declared first and matched `reset` as a model name | Declare the fixed route before the parameterised one | Manual + used by every integration test |
| 3 | When the primary was skipped because its circuit was OPEN, `fallback_used` was **false** although the backup served the request | "Fallback" was defined as "more than one provider was called" | Redefined as "served by a deployment other than the first choice" | `test_circuit_opens_skips_and_recovers`, metrics |
| 4 | Admin login brute-force protection could lock **every** admin out at once | Attempts were counted per client IP - but all logins arrive from the dashboard server's single IP | Count attempts per email address instead | Browser test of the login flow |
| 5 | After one wrong password, the login form also cleared the email field | React 19 resets uncontrolled forms after a server action | Return the email in the action state and use it as the field's default value | Playwright login test (wrong then right password) |
| 6 | The first measurement run reported only **61 % success** with healthy providers | The test team's limit was 60 requests/minute - the gateway's own rate limiter correctly rejected the rest | `scripts/measure.py` checks the remaining quota first and asks for a high-limit team | Re-run: 100 % |
| 7 | "Primary hangs" measurement showed **0.0 s** instead of the 5 s timeout | The circuit breaker was still OPEN from the previous outage test, so the primary was skipped, not timed out | Wait for the cooldown and send a probe request before the timeout test | Re-run: 5.0 s average |
| 8 | Rate-limit accuracy looked "wrong" for a large burst (more allowed than the remaining quota) | Tokens legitimately refill while a multi-second burst runs | Expected maximum = remaining + refill during the burst; gateway exposes `X-RateLimit-Limit-*` headers | Measured: 439 allowed, maximum possible 441 |
| 9 | (Windows setup) `alembic` failed with *password authentication failed* | A second PostgreSQL / an old Docker volume answered on port 5432 | Docker Postgres moved to port **5433**; old volume recreated with `docker compose down -v` | `alembic upgrade head` succeeded |
| 10 | (Windows setup) Requests hung until the client timed out | `uvicorn --reload` keeps the port open even when the app fails to import (missing file) | Always check the gateway window for a traceback; `Test-Path` checks for new files | Gateway starts with "Application startup complete" |
