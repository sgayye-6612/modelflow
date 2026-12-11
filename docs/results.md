# Measured results

Generate this file on your own machine (it overwrites this placeholder):

```powershell
cd backend
$env:MODELFLOW_API_KEY="mf_live_..."   # key from a team with 300+ requests/minute
python -m scripts.measure
```

The script measures, against the SIMULATED fake provider: baseline success rate and gateway latency
(p50/p95/p99), fallback success rate during an outage, calls wasted on a broken provider (circuit
breaker), timeout + fallback behaviour, all-providers-down handling, rate-limit accuracy under a
concurrent burst, and streaming time-to-first-token.
