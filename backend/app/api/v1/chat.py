"""
POST /v1/chat/completions

Flow:
  1. auth (dependency)          4. reserve budget (worst case)
  2. resolve model -> chain     5. call provider (first target; Phase 8 adds fallback)
  3. rate limit (Redis)         6. settle budget with REAL cost, log, respond
"""
import logging
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.api_key import AuthContext, require_api_key
from app.budget.manager import reserve_budget, settle_budget
from app.core.errors import GatewayError
from app.core.tokens import estimate_input_tokens
from app.db.models import (
    ModelDeployment,
    RequestAttempt,
    RequestLog,
    RoutingPolicy,
    RoutingPolicyTarget,
)
from app.db.session import get_db
from app.pricing.calculator import calculate_cost_micros, get_current_price
from app.providers.base import NormalizedRequest, ProviderError, ProviderTimeout
from app.providers.credentials import get_provider_api_key
from app.providers.registry import get_adapter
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


async def resolve_deployments(db: AsyncSession, model: str) -> list[ModelDeployment]:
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
        return [
            t.deployment
            for t in policy.targets
            if t.deployment.enabled and t.deployment.provider.enabled
        ]

    dep = await db.scalar(
        select(ModelDeployment)
        .where(ModelDeployment.name == model, ModelDeployment.enabled.is_(True))
        .options(selectinload(ModelDeployment.provider))
    )
    return [dep] if dep and dep.provider.enabled else []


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


@router.post("/v1/chat/completions", response_model=ChatCompletionResponse)
async def chat_completions(
    body: ChatCompletionRequest,
    request: Request,
    response: Response,
    auth: AuthContext = Depends(require_api_key),
    db: AsyncSession = Depends(get_db),
):
    if body.stream:
        raise GatewayError(400, "stream_not_supported", "Streaming arrives in a later phase")

    deployments = await resolve_deployments(db, body.model)
    if not deployments:
        raise GatewayError(404, "model_not_found", f"Unknown or disabled model '{body.model}'")

    messages = [m.model_dump() for m in body.messages]
    est_input = estimate_input_tokens(messages)
    tokens_needed = est_input + body.max_tokens  # worst case: full max_tokens answer

    # ---------- 1. Rate limit ----------
    if tokens_needed > auth.tpm_limit:
        raise GatewayError(400, "request_too_large", "This single request exceeds your team's tokens-per-minute limit")
    rl = await check_rate_limit(auth.team_id, auth.rpm_limit, auth.tpm_limit, tokens_needed)
    if not rl.allowed:
        await log_rejection(db, auth, body.model, 429, "rate_limited")
        raise GatewayError(
            429, "rate_limited", "Team rate limit exceeded",
            headers={"Retry-After": str(rl.retry_after_s)},
        )
    response.headers["X-RateLimit-Remaining-Requests"] = str(rl.rpm_remaining)
    response.headers["X-RateLimit-Remaining-Tokens"] = str(rl.tpm_remaining)

    # ---------- 2. Budget reservation (worst case across the whole chain) ----------
    worst_case = 0
    for d in deployments:
        price = await get_current_price(db, d.id)
        worst_case = max(worst_case, calculate_cost_micros(price, est_input, body.max_tokens))
    allowed, hold = await reserve_budget(db, auth.team_id, request.state.request_id, worst_case)
    if not allowed:
        await log_rejection(db, auth, body.model, 402, "budget_exceeded")
        raise GatewayError(402, "budget_exceeded", "This request could exceed the team's remaining monthly budget")

    # ---------- 3. Call provider, then ALWAYS settle the budget ----------
    cost = 0
    try:
        deployment = deployments[0]  # Phase 8 replaces this with the fallback loop
        adapter = get_adapter(deployment.provider.name)
        if adapter is None:
            raise GatewayError(503, "provider_not_configured", "No adapter for this provider")
        api_key = await get_provider_api_key(db, deployment.provider_id)
        if adapter.requires_api_key and not api_key:
            raise GatewayError(503, "provider_not_configured", "No API key stored for this provider")

        normalized = NormalizedRequest(messages=messages, max_tokens=body.max_tokens, temperature=body.temperature)

        started = time.perf_counter()
        result = None
        error: ProviderError | None = None
        try:
            result = await adapter.chat(
                normalized,
                base_url=deployment.provider.base_url,
                provider_model=deployment.provider_model,
                api_key=api_key,
                timeout_s=deployment.timeout_ms / 1000,
            )
        except ProviderError as exc:
            error = exc
        latency_ms = int((time.perf_counter() - started) * 1000)

        if result:
            http_status = 200
            price = await get_current_price(db, deployment.id)
            cost = calculate_cost_micros(price, result.input_tokens, result.output_tokens)
        elif isinstance(error, ProviderTimeout):
            http_status = 504
        else:
            http_status = 502

        # ---- record usage (metadata only - never the prompt or the answer) ----
        now = datetime.now(timezone.utc)
        log = RequestLog(
            team_id=auth.team_id,
            api_key_id=auth.api_key_id,
            requested_model=body.model,
            final_deployment_id=deployment.id if result else None,
            status="success" if result else "error",
            http_status=http_status,
            error_code=None if result else error.error_class,
            input_tokens=result.input_tokens if result else 0,
            output_tokens=result.output_tokens if result else 0,
            cost_micros=cost,
            latency_ms=latency_ms,
            fallback_used=False,
            attempt_count=1,
            created_at=now,
        )
        log.attempts.append(
            RequestAttempt(
                deployment_id=deployment.id,
                attempt_no=1,
                outcome="success" if result else "error",
                error_class=None if result else error.error_class,
                upstream_status=None if result else error.upstream_status,
                latency_ms=latency_ms,
                created_at=now,
            )
        )
        db.add(log)
        try:
            await db.commit()
        except Exception:
            await db.rollback()  # losing a log row must never break the user's response
            logger.exception("Failed to write request log request_id=%s", request.state.request_id)
    finally:
        # Runs on success, failure AND unexpected crashes: release the hold, add the real cost
        try:
            remaining = await settle_budget(hold, cost)
            if remaining is not None:
                response.headers["X-ModelFlow-Budget-Remaining-Micros"] = str(max(0, remaining))
        except Exception:
            logger.exception("Budget settle failed (hold will expire) request_id=%s", request.state.request_id)

    if error:
        if http_status == 504:
            raise GatewayError(504, "upstream_timeout", "The AI provider timed out")
        raise GatewayError(502, "provider_error", f"AI provider failed ({error.error_class})")

    response.headers["X-ModelFlow-Provider"] = deployment.provider.name
    response.headers["X-ModelFlow-Deployment"] = deployment.name
    response.headers["X-ModelFlow-Cost-Micros"] = str(cost)

    return ChatCompletionResponse(
        id=f"chatcmpl-{uuid.uuid4().hex}",
        created=int(now.timestamp()),
        model=body.model,
        choices=[Choice(message=ChoiceMessage(content=result.content), finish_reason=result.finish_reason)],
        usage=Usage(
            prompt_tokens=result.input_tokens,
            completion_tokens=result.output_tokens,
            total_tokens=result.input_tokens + result.output_tokens,
        ),
    )