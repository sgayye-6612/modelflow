"""
POST /v1/chat/completions   (OpenAI-compatible, with or without "stream": true)

Flow:
  1. auth (dependency)            4. reserve budget (worst case across the chain)
  2. resolve model -> chain       5. execute with FALLBACK + CIRCUIT BREAKER
  3. rate limit (Redis)           6. settle budget with REAL cost, log every attempt, respond
"""
import json
import logging
import math
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

import anyio
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.api_key import AuthContext, require_api_key
from app.budget.manager import BudgetHold, reserve_budget, settle_budget
from app.circuit_breaker import breaker
from app.core.errors import GatewayError
from app.core.tokens import estimate_input_tokens
from app.db.models import (
    ModelDeployment,
    RequestAttempt,
    RequestLog,
    RoutingPolicy,
    RoutingPolicyTarget,
)
from app.db.session import SessionLocal, get_db
from app.execution.executor import ExecutionResult, execute_with_fallback
from app.observability.metrics import (
    COST_MICROS,
    FALLBACKS,
    REJECTIONS,
    REQUEST_LATENCY,
    REQUESTS,
    TOKENS,
    set_circuit_state,
)
from app.observability.tracing import tracer
from app.pricing.calculator import calculate_cost_micros, get_current_price
from app.providers.base import NormalizedRequest, ProviderBadRequest, ProviderError, ProviderTimeout
from app.ratelimit.token_bucket import check_rate_limit
from app.schemas.chat import (
    ChatCompletionRequest,
    ChatCompletionResponse,
    Choice,
    ChoiceMessage,
    Usage,
)

router = APIRouter()
logger = logging.getLogger("modelflow")


@dataclass
class Route:
    deployments: list[ModelDeployment]
    max_attempts: int
    deadline_ms: int


async def resolve_route(db: AsyncSession, model: str) -> Route | None:
    """'model' can be a routing alias (e.g. 'default') or a deployment name (e.g. 'fake-primary')."""
    policy = await db.scalar(
        select(RoutingPolicy)
        .where(RoutingPolicy.alias == model, RoutingPolicy.enabled.is_(True))
        .options(
            selectinload(RoutingPolicy.targets)
            .selectinload(RoutingPolicyTarget.deployment)
            .selectinload(ModelDeployment.provider)
        )
    )
    if policy:
        deps = [t.deployment for t in policy.targets if t.deployment.enabled and t.deployment.provider.enabled]
        return Route(deps, policy.max_attempts, policy.total_deadline_ms) if deps else None

    dep = await db.scalar(
        select(ModelDeployment)
        .where(ModelDeployment.name == model, ModelDeployment.enabled.is_(True))
        .options(selectinload(ModelDeployment.provider))
    )
    if dep and dep.provider.enabled:
        # a single deployment: allow 2 calls (the connect-error retry), no fallback
        return Route([dep], 2, dep.timeout_ms * 2 + 1_000)
    return None


async def log_rejection(db: AsyncSession, auth: AuthContext, model: str, http_status: int, code: str) -> None:
    """Rejected requests are logged too - that's how we measure limit enforcement later."""
    db.add(
        RequestLog(
            team_id=auth.team_id,
            api_key_id=auth.api_key_id,
            requested_model=model,
            status="rejected",
            http_status=http_status,
            error_code=code,
            attempt_count=0,
            created_at=datetime.now(timezone.utc),
        )
    )
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Failed to log rejection")


def failure_to_http(ex: ExecutionResult) -> tuple[int, str, str]:
    """Pick the right status code when every attempt failed."""
    if ex.calls_made == 0:
        reasons = {a.error_class for a in ex.attempts}
        if "circuit_open" in reasons:
            return 503, "all_providers_unavailable", "All providers for this model are temporarily unavailable"
        return 503, "provider_not_configured", "No configured provider for this model"
    if isinstance(ex.last_error, ProviderBadRequest):
        return 400, "provider_rejected_request", "The AI provider rejected this request"
    if isinstance(ex.last_error, ProviderTimeout):
        return 504, "upstream_timeout", "The AI provider timed out"
    return 502, "all_providers_failed", f"All providers failed (last: {ex.last_error.error_class})"


async def write_request_log(
    db: AsyncSession, auth: AuthContext, model: str, ex: ExecutionResult, *, status: str, http_status: int,
    error_code: str | None, input_tokens: int, output_tokens: int, cost: int, latency_ms: int, request_id: str,
) -> None:
    """One row per request + one row per attempt. Metadata only - never the prompt or the answer."""
    log = RequestLog(
        team_id=auth.team_id,
        api_key_id=auth.api_key_id,
        requested_model=model,
        final_deployment_id=ex.deployment.id if ex.deployment else None,
        status=status,
        http_status=http_status,
        error_code=error_code,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_micros=cost,
        latency_ms=latency_ms,
        fallback_used=ex.fallback_used,
        attempt_count=ex.calls_made,
        created_at=datetime.now(timezone.utc),
    )
    for a in ex.attempts:
        log.attempts.append(
            RequestAttempt(
                deployment_id=a.deployment.id, attempt_no=a.attempt_no, outcome=a.outcome,
                error_class=a.error_class, upstream_status=a.upstream_status,
                latency_ms=a.latency_ms, created_at=a.at,
            )
        )
    db.add(log)
    try:
        await db.commit()
    except Exception:
        await db.rollback()  # losing a log row must never break the user's response
        logger.exception("Failed to write request log request_id=%s", request_id)


def record_metrics(auth: AuthContext, model: str, ex: ExecutionResult, outcome: str, http_status: int,
                   latency_ms: int, input_tokens: int, output_tokens: int, cost: int) -> None:
    REQUEST_LATENCY.labels(model, outcome).observe(latency_ms / 1000)
    REQUESTS.labels(model, outcome, str(http_status)).inc()
    if ex.deployment:
        prov, dep_name = ex.deployment.provider.name, ex.deployment.name
        TOKENS.labels(prov, dep_name, "input").inc(input_tokens)
        TOKENS.labels(prov, dep_name, "output").inc(output_tokens)
        if ex.fallback_used:
            FALLBACKS.labels(model, dep_name).inc()
        if cost:
            COST_MICROS.labels(auth.team_name, prov).inc(cost)


def _sse(data: dict | str) -> str:
    return f"data: {data if isinstance(data, str) else json.dumps(data)}\n\n"


@router.post("/v1/chat/completions", response_model=ChatCompletionResponse)
async def chat_completions(
    body: ChatCompletionRequest,
    request: Request,
    response: Response,
    auth: AuthContext = Depends(require_api_key),
    db: AsyncSession = Depends(get_db),
):
    request_id = request.state.request_id
    route = await resolve_route(db, body.model)
    if route is None:
        REQUESTS.labels("unknown", "rejected", "404").inc()
        raise GatewayError(404, "model_not_found", f"Unknown or disabled model '{body.model}'")

    messages = [m.model_dump() for m in body.messages]
    est_input = estimate_input_tokens(messages)
    tokens_needed = est_input + body.max_tokens  # worst case: full max_tokens answer

    # ---------- 1. Rate limit ----------
    if tokens_needed > auth.tpm_limit:
        raise GatewayError(400, "request_too_large", "This single request exceeds your team's tokens-per-minute limit")
    with tracer.start_as_current_span("gateway.rate_limit"):
        rl = await check_rate_limit(auth.team_id, auth.rpm_limit, auth.tpm_limit, tokens_needed)
    if not rl.allowed:
        REJECTIONS.labels(auth.team_name, "rate_limited").inc()
        REQUESTS.labels(body.model, "rejected", "429").inc()
        await log_rejection(db, auth, body.model, 429, "rate_limited")
        raise GatewayError(429, "rate_limited", "Team rate limit exceeded",
                           headers={"Retry-After": str(rl.retry_after_s)})
    limit_headers = {
        "X-RateLimit-Limit-Requests": str(auth.rpm_limit),
        "X-RateLimit-Limit-Tokens": str(auth.tpm_limit),
        "X-RateLimit-Remaining-Requests": str(rl.rpm_remaining),
        "X-RateLimit-Remaining-Tokens": str(rl.tpm_remaining),
    }

    # ---------- 2. Budget reservation (worst case across the whole chain) ----------
    worst_case = 0
    for d in route.deployments:
        price = await get_current_price(db, d.id)
        worst_case = max(worst_case, calculate_cost_micros(price, est_input, body.max_tokens))
    with tracer.start_as_current_span("gateway.budget_reserve"):
        allowed, hold = await reserve_budget(db, auth.team_id, request_id, worst_case)
    if not allowed:
        REJECTIONS.labels(auth.team_name, "budget_exceeded").inc()
        REQUESTS.labels(body.model, "rejected", "402").inc()
        await log_rejection(db, auth, body.model, 402, "budget_exceeded")
        raise GatewayError(402, "budget_exceeded", "This request could exceed the team's remaining monthly budget")

    normalized = NormalizedRequest(messages=messages, max_tokens=body.max_tokens, temperature=body.temperature)
    started = time.perf_counter()

    # ---------- 3a. Streaming ----------
    if body.stream:
        try:
            ex = await execute_with_fallback(db, route.deployments, normalized, route.max_attempts,
                                             route.deadline_ms, stream=True)
        except BaseException:
            await settle_budget(hold, 0)
            raise
        if not ex.succeeded:
            # Nothing was streamed yet, so we can still return a normal JSON error
            await settle_budget(hold, 0)
            http_status, code, message = failure_to_http(ex)
            latency_ms = int((time.perf_counter() - started) * 1000)
            record_metrics(auth, body.model, ex, "error", http_status, latency_ms, 0, 0, 0)
            await write_request_log(db, auth, body.model, ex, status="error", http_status=http_status,
                                    error_code=code, input_tokens=0, output_tokens=0, cost=0,
                                    latency_ms=latency_ms, request_id=request_id)
            raise GatewayError(http_status, code, message, headers={"X-ModelFlow-Attempts": str(ex.calls_made)})

        headers = limit_headers | {
            "X-ModelFlow-Provider": ex.deployment.provider.name,
            "X-ModelFlow-Deployment": ex.deployment.name,
            "X-ModelFlow-Fallback": str(ex.fallback_used).lower(),
            "X-ModelFlow-Attempts": str(ex.calls_made),
            "Cache-Control": "no-cache",
        }
        return StreamingResponse(
            _stream_events(ex, auth, body.model, est_input, hold, started, request_id),
            media_type="text/event-stream",
            headers=headers,
        )

    # ---------- 3b. Normal request: execute, then ALWAYS settle the budget ----------
    cost = 0
    try:
        ex = await execute_with_fallback(db, route.deployments, normalized, route.max_attempts, route.deadline_ms)
        latency_ms = int((time.perf_counter() - started) * 1000)
        in_tok = ex.response.input_tokens if ex.response else 0
        out_tok = ex.response.output_tokens if ex.response else 0
        if ex.response:
            http_status, error_code, error_message = 200, None, None
            price = await get_current_price(db, ex.deployment.id)
            cost = calculate_cost_micros(price, in_tok, out_tok)
        else:
            http_status, error_code, error_message = failure_to_http(ex)
        outcome = "success" if ex.response else "error"
        record_metrics(auth, body.model, ex, outcome, http_status, latency_ms, in_tok, out_tok, cost)
        await write_request_log(db, auth, body.model, ex, status=outcome, http_status=http_status,
                                error_code=error_code, input_tokens=in_tok, output_tokens=out_tok, cost=cost,
                                latency_ms=latency_ms, request_id=request_id)
    finally:
        # Runs on success, failure AND unexpected crashes: release the hold, add the real cost
        try:
            remaining = await settle_budget(hold, cost)
            if remaining is not None:
                response.headers["X-ModelFlow-Budget-Remaining-Micros"] = str(max(0, remaining))
        except Exception:
            logger.exception("Budget settle failed (hold will expire) request_id=%s", request_id)

    if not ex.response:
        raise GatewayError(http_status, error_code, error_message, headers={"X-ModelFlow-Attempts": str(ex.calls_made)})

    for k, v in limit_headers.items():
        response.headers[k] = v
    response.headers["X-ModelFlow-Provider"] = ex.deployment.provider.name
    response.headers["X-ModelFlow-Deployment"] = ex.deployment.name
    response.headers["X-ModelFlow-Fallback"] = str(ex.fallback_used).lower()
    response.headers["X-ModelFlow-Attempts"] = str(ex.calls_made)
    response.headers["X-ModelFlow-Cost-Micros"] = str(cost)

    return ChatCompletionResponse(
        id=f"chatcmpl-{uuid.uuid4().hex}",
        created=int(time.time()),
        model=body.model,
        choices=[Choice(message=ChoiceMessage(content=ex.response.content), finish_reason=ex.response.finish_reason)],
        usage=Usage(prompt_tokens=in_tok, completion_tokens=out_tok, total_tokens=in_tok + out_tok),
    )


async def _stream_events(ex: ExecutionResult, auth: AuthContext, model: str, est_input: int,
                         hold: BudgetHold | None, started: float, request_id: str):
    """Forward provider chunks to the client in OpenAI's SSE format, then bill the REAL usage.

    If the provider doesn't report usage (or the stream breaks), tokens are ESTIMATED from the
    text that was actually delivered - the provider most likely charged for it.
    """
    chunk_id = f"chatcmpl-{uuid.uuid4().hex}"
    created = int(time.time())
    text_chars = 0
    in_tok = out_tok = None
    finish_reason = None
    error_code = None
    finished = False  # becomes True once we've sent [DONE] (normally or after an error)

    def chunk_event(delta: dict, finish: str | None = None) -> str:
        return _sse({"id": chunk_id, "object": "chat.completion.chunk", "created": created, "model": model,
                     "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})

    try:
        yield chunk_event({"role": "assistant"})
        chunk = ex.first_chunk
        while True:
            if chunk.text:
                text_chars += len(chunk.text)
                yield chunk_event({"content": chunk.text})
            if chunk.input_tokens is not None:
                in_tok = chunk.input_tokens
            if chunk.output_tokens is not None:
                out_tok = chunk.output_tokens
            if chunk.finish_reason:
                finish_reason = chunk.finish_reason
            try:
                chunk = await ex.stream.__anext__()
            except StopAsyncIteration:
                break

        in_tok = in_tok if in_tok is not None else est_input
        out_tok = out_tok if out_tok is not None else math.ceil(text_chars / 4)
        yield chunk_event({}, finish_reason or "stop")
        # Same as OpenAI's stream_options.include_usage: a final chunk with usage and no choices
        yield _sse({"id": chunk_id, "object": "chat.completion.chunk", "created": created, "model": model,
                    "choices": [], "usage": {"prompt_tokens": in_tok, "completion_tokens": out_tok,
                                             "total_tokens": in_tok + out_tok}})
        yield _sse("[DONE]")
        finished = True
    except ProviderError as exc:
        # Headers are already sent - we can't change the status code or fall back any more.
        error_code = "stream_interrupted"
        state = await breaker.record_failure(ex.deployment.id) if exc.counts_for_breaker else None
        if state:
            set_circuit_state(ex.deployment.name, state)
        yield _sse({"error": {"code": error_code, "message": "The AI provider stopped mid-stream",
                              "request_id": request_id}})
        yield _sse("[DONE]")
        finished = True
    finally:
        # Shielded: this accounting must finish even if the client disconnected (task cancelled)
        with anyio.CancelScope(shield=True):
            if not finished and error_code is None:
                error_code = "client_disconnected"  # the client went away; we still bill what was generated
            in_tok = in_tok if in_tok is not None else est_input
            out_tok = out_tok if out_tok is not None else math.ceil(text_chars / 4)
            try:
                await ex.stream.aclose()  # close the provider connection if still open
            except Exception:
                pass
            latency_ms = int((time.perf_counter() - started) * 1000)
            outcome = "success" if error_code is None else "error"
            cost = 0
            try:
                async with SessionLocal() as db:
                    price = await get_current_price(db, ex.deployment.id)
                    cost = calculate_cost_micros(price, in_tok, out_tok)
                    await write_request_log(db, auth, model, ex, status=outcome, http_status=200,
                                            error_code=error_code, input_tokens=in_tok, output_tokens=out_tok,
                                            cost=cost, latency_ms=latency_ms, request_id=request_id)
                record_metrics(auth, model, ex, outcome, 200, latency_ms, in_tok, out_tok, cost)
            except Exception:
                logger.exception("Stream accounting failed request_id=%s", request_id)
            try:
                await settle_budget(hold, cost)
            except Exception:
                logger.exception("Budget settle failed (hold will expire) request_id=%s", request_id)
