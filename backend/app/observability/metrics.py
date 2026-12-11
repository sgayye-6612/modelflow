"""
Prometheus metrics. Prometheus scrapes GET /metrics every few seconds; Grafana draws the graphs.

Label rule: only LOW-cardinality labels (provider, deployment, outcome...).
Never user input, prompts, request IDs or API keys - each unique label value creates
a new time series, and unbounded values would blow up Prometheus' memory.
"""
from prometheus_client import Counter, Gauge, Histogram

LATENCY_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60)

REQUESTS = Counter(
    "modelflow_requests_total", "Gateway requests by final outcome", ["model", "outcome", "http_status"]
)
REQUEST_LATENCY = Histogram(
    "modelflow_request_duration_seconds", "End-to-end gateway latency", ["model", "outcome"],
    buckets=LATENCY_BUCKETS,
)
PROVIDER_ATTEMPTS = Counter(
    "modelflow_provider_attempts_total", "Calls to providers (and skips)",
    ["provider", "deployment", "outcome", "error_class"],
)
PROVIDER_LATENCY = Histogram(
    "modelflow_provider_latency_seconds", "Latency of individual provider calls", ["provider", "deployment"],
    buckets=LATENCY_BUCKETS,
)
FALLBACKS = Counter(
    "modelflow_fallbacks_total", "Requests served by a non-first-choice deployment", ["model", "served_by"]
)
CIRCUIT_STATE = Gauge(
    "modelflow_circuit_state", "Circuit breaker state: 0=closed 1=half_open 2=open", ["deployment"]
)
REJECTIONS = Counter(
    "modelflow_rejections_total", "Requests rejected before reaching a provider", ["team", "reason"]
)
TOKENS = Counter("modelflow_tokens_total", "Tokens processed", ["provider", "deployment", "direction"])
COST_MICROS = Counter("modelflow_cost_micros_total", "Estimated spend in micro-dollars", ["team", "provider"])

_STATE_VALUE = {"closed": 0, "half_open": 1, "open": 2}


def set_circuit_state(deployment: str, state: str) -> None:
    CIRCUIT_STATE.labels(deployment=deployment).set(_STATE_VALUE.get(state, 0))
