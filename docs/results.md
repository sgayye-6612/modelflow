# Measured results

> **SIMULATED provider.** Measured on 2026-12-12 07:04 UTC on `Windows 11`, Python 3.12.16,
> against `fake-provider` (not OpenAI/Anthropic). These numbers show the gateway's own behaviour:
> fallback, circuit breaking, limits and overhead. Re-run with `python -m scripts.measure`.

| Measurement | Result | Notes |
|---|---|---|
| Baseline success rate (100 sequential requests) | 100% | all providers healthy |
| Gateway latency p50 / p95 / p99 | 61.8 / 83.0 / 90.3 ms | includes the fake provider (~1-5 ms); excludes real LLM time |
| Fallback success rate (primary down, 100 requests) | 100% | 100 served by fallback |
| Calls wasted on the broken primary | 5 of 100 | circuit breaker opened; 95 requests skipped it entirely |
| Primary hangs -> served after timeout + fallback | 3/3 succeeded | avg 5.3 s (= deployment timeout) |
| All providers down | HTTP 502 | all_providers_failed |
| Rate-limit accuracy (concurrent burst) | 1049 allowed, max possible 1809: OK - never exceeded | 999 left + refill during 48.6s burst; 0 rejected with 429 |
| Streaming time-to-first-token p50 | 44.5 ms | 10/10 streams delivered text |
