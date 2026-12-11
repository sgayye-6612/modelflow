"""
Try deployments in order until one succeeds - the fallback engine.

Rules (designed to avoid useless retries and duplicate charges):
  * circuit OPEN               -> skip the deployment without calling it
  * connect error              -> retry the SAME deployment once (request never left, so no charge)
  * bad request (400 etc.)     -> STOP. Every provider would reject it, and each try could cost money
  * 429 / 5xx / auth / timeout -> move on to the NEXT deployment
  * hard caps: policy max_attempts (real provider calls) and a total deadline

Streaming: the same rules apply until the FIRST chunk arrives. After that the client has
already received data, so switching providers is impossible - a later failure ends the stream.
"""
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.circuit_breaker import breaker
from app.observability.metrics import PROVIDER_ATTEMPTS, PROVIDER_LATENCY, set_circuit_state
from app.observability.tracing import tracer
from app.db.models import ModelDeployment
from collections.abc import AsyncIterator

from app.providers.base import (
    NormalizedRequest,
    NormalizedResponse,
    ProviderConnectError,
    ProviderError,
    ProviderServerError,
    StreamChunk,
)
from app.providers.credentials import get_provider_api_key
from app.providers.registry import get_adapter

logger = logging.getLogger("modelflow")


@dataclass
class AttemptRecord:
    deployment: ModelDeployment
    attempt_no: int  # 0 = skipped, never called
    outcome: str  # success | error | skipped
    error_class: str | None
    upstream_status: int | None
    latency_ms: int
    at: datetime


@dataclass
class ExecutionResult:
    response: NormalizedResponse | None = None
    deployment: ModelDeployment | None = None
    attempts: list[AttemptRecord] = field(default_factory=list)
    last_error: ProviderError | None = None
    first_choice_id: object = None  # the deployment we WANTED to use (first in the chain)
    # streaming only: the first chunk (already received) and the rest of the stream
    first_chunk: StreamChunk | None = None
    stream: AsyncIterator[StreamChunk] | None = None

    @property
    def succeeded(self) -> bool:
        return self.deployment is not None

    @property
    def calls_made(self) -> int:
        return sum(1 for a in self.attempts if a.outcome != "skipped")

    @property
    def fallback_used(self) -> bool:
        # served, but NOT by the first-choice deployment (it failed or its circuit was open)
        return self.deployment is not None and self.deployment.id != self.first_choice_id


async def execute_with_fallback(
    db: AsyncSession,
    deployments: list[ModelDeployment],
    request: NormalizedRequest,
    max_attempts: int,
    deadline_ms: int,
    stream: bool = False,
) -> ExecutionResult:
    result = ExecutionResult(first_choice_id=deployments[0].id if deployments else None)
    started = time.perf_counter()
    calls = 0

    def skip(dep: ModelDeployment, reason: str) -> None:
        result.attempts.append(
            AttemptRecord(dep, 0, "skipped", reason, None, 0, datetime.now(timezone.utc))
        )
        PROVIDER_ATTEMPTS.labels(dep.provider.name, dep.name, "skipped", reason).inc()

    for dep in deployments:
        if calls >= max_attempts:
            break
        remaining_ms = deadline_ms - (time.perf_counter() - started) * 1000
        if remaining_ms <= 100:
            break

        adapter = get_adapter(dep.provider.name)
        api_key = await get_provider_api_key(db, dep.provider_id)
        if adapter is None or (adapter.requires_api_key and not api_key):
            skip(dep, "not_configured")
            continue

        decision = await breaker.allow_request(dep.id, probe_ttl_ms=dep.timeout_ms + 5_000)
        set_circuit_state(dep.name, decision.state)
        if not decision.allowed:
            skip(dep, "circuit_open")
            continue

        connect_retry_used = False
        while calls < max_attempts:
            remaining_ms = deadline_ms - (time.perf_counter() - started) * 1000
            timeout_s = max(0.1, min(dep.timeout_ms, remaining_ms) / 1000)
            calls += 1
            t0 = time.perf_counter()
            span = tracer.start_span(
                "provider.attempt",
                attributes={"deployment": dep.name, "provider": dep.provider.name, "attempt": calls},
            )
            try:
                call_args = dict(base_url=dep.provider.base_url, provider_model=dep.provider_model,
                                 api_key=api_key, timeout_s=timeout_s)
                if stream:
                    gen = adapter.stream(request, **call_args)
                    try:
                        first = await gen.__anext__()  # wait for the FIRST chunk only
                    except StopAsyncIteration:
                        raise ProviderServerError("Provider returned an empty stream")
                else:
                    response = await adapter.chat(request, **call_args)
            except ProviderError as exc:
                latency = int((time.perf_counter() - t0) * 1000)
                span.set_attribute("outcome", "error")
                span.set_attribute("error_class", exc.error_class)
                span.end()
                PROVIDER_ATTEMPTS.labels(dep.provider.name, dep.name, "error", exc.error_class).inc()
                PROVIDER_LATENCY.labels(dep.provider.name, dep.name).observe(latency / 1000)
                result.attempts.append(
                    AttemptRecord(dep, calls, "error", exc.error_class, exc.upstream_status, latency,
                                  datetime.now(timezone.utc))
                )
                result.last_error = exc
                if exc.counts_for_breaker:
                    state = await breaker.record_failure(dep.id)
                    set_circuit_state(dep.name, state)
                    if state == "open":
                        logger.warning("Circuit OPEN for deployment=%s", dep.name)

                if isinstance(exc, ProviderConnectError) and not connect_retry_used:
                    connect_retry_used = True
                    continue  # safe: request never reached the provider
                if not exc.fallback_ok:
                    return result  # e.g. 400 - don't spend money on other providers
                break  # next deployment
            else:
                latency = int((time.perf_counter() - t0) * 1000)
                span.set_attribute("outcome", "success")
                span.end()
                PROVIDER_ATTEMPTS.labels(dep.provider.name, dep.name, "success", "none").inc()
                PROVIDER_LATENCY.labels(dep.provider.name, dep.name).observe(latency / 1000)
                result.attempts.append(
                    AttemptRecord(dep, calls, "success", None, None, latency, datetime.now(timezone.utc))
                )
                set_circuit_state(dep.name, await breaker.record_success(dep.id))
                result.deployment = dep
                if stream:
                    result.first_chunk, result.stream = first, gen
                else:
                    result.response = response
                return result

    return result
