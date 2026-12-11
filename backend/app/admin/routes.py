"""
Admin API used by the Next.js dashboard. Every endpoint except /login needs an admin token.

Security notes:
  * provider API keys are WRITE-ONLY here: we return only a hint like "...a9F2"
  * new ModelFlow API keys are shown ONCE in the create response, then only their prefix
  * every change is written to the audit log
"""
import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Date, and_, cast, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.admin.schemas import KeyCreate, LoginRequest, ProviderKeyUpdate, TeamCreate, TeamUpdate
from app.admin.security import AdminContext, create_token, require_admin, verify_password
from app.circuit_breaker import breaker
from app.core.crypto import encrypt_secret
from app.core.errors import GatewayError
from app.core.redis import redis_client
from app.core.security import generate_api_key
from app.db.models import (
    AdminUser,
    ApiKey,
    AuditLog,
    ModelDeployment,
    ModelPricing,
    Provider,
    ProviderCredential,
    RequestAttempt,
    RequestLog,
    Team,
    TeamBudget,
)
from app.db.session import get_db
from app.providers.registry import get_adapter

router = APIRouter(prefix="/admin", tags=["admin"])

LOGIN_ATTEMPTS_PER_MINUTE = 5


def _usd(micros: int | None) -> float:
    return round((micros or 0) / 1_000_000, 6)


def _month_start() -> datetime:
    return datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def _audit(db: AsyncSession, admin: AdminContext, action: str, entity: str, entity_id, details: str):
    db.add(AuditLog(admin_user_id=admin.id, action=action, entity=entity,
                    entity_id=str(entity_id) if entity_id else None, details=details))


# ============================ auth ============================
@router.post("/auth/login")
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    # Brute-force protection, counted PER EMAIL (5 tries/minute). Counting per IP would lock out
    # every admin at once, because all logins arrive from the dashboard server's single IP.
    email = body.email.lower().strip()
    key = "admin_login:" + hashlib.sha256(email.encode()).hexdigest()[:24]
    attempts = await redis_client.incr(key)
    if attempts == 1:
        await redis_client.expire(key, 60)
    if attempts > LOGIN_ATTEMPTS_PER_MINUTE:
        raise GatewayError(429, "too_many_attempts", "Too many login attempts, wait a minute")

    admin = await db.scalar(select(AdminUser).where(AdminUser.email == email))
    # Same error for "no such user" and "wrong password"
    if admin is None or not admin.is_active or not verify_password(body.password, admin.password_hash):
        raise GatewayError(401, "invalid_credentials", "Wrong email or password")
    await redis_client.delete(key)  # successful login resets the counter

    admin.last_login_at = datetime.now(timezone.utc)
    await db.commit()
    token, expires = create_token(admin)
    return {"token": token, "expires_at": expires.isoformat(), "email": admin.email}


@router.get("/auth/me")
async def me(admin: AdminContext = Depends(require_admin)):
    return {"id": str(admin.id), "email": admin.email}


# ============================ overview ============================
@router.get("/overview")
async def overview(admin: AdminContext = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    row = (
        await db.execute(
            select(
                func.count().label("total"),
                func.count().filter(RequestLog.status == "success").label("ok"),
                func.count().filter(RequestLog.status == "error").label("errors"),
                func.count().filter(RequestLog.status == "rejected").label("rejected"),
                func.count().filter(RequestLog.fallback_used.is_(True)).label("fallbacks"),
                func.coalesce(func.sum(RequestLog.input_tokens + RequestLog.output_tokens), 0).label("tokens"),
                func.percentile_cont(0.5).within_group(RequestLog.latency_ms)
                .filter(RequestLog.status != "rejected").label("p50"),
                func.percentile_cont(0.95).within_group(RequestLog.latency_ms)
                .filter(RequestLog.status != "rejected").label("p95"),
            ).where(RequestLog.created_at >= since)
        )
    ).one()
    spend_month = await db.scalar(
        select(func.coalesce(func.sum(RequestLog.cost_micros), 0)).where(RequestLog.created_at >= _month_start())
    )
    served = row.ok + row.errors
    return {
        "last_24h": {
            "requests": row.total,
            "success": row.ok,
            "errors": row.errors,
            "rejected": row.rejected,
            "success_rate_pct": round(100 * row.ok / served, 2) if served else None,
            "fallbacks": row.fallbacks,
            "tokens": int(row.tokens),
            "latency_p50_ms": round(row.p50) if row.p50 is not None else None,
            "latency_p95_ms": round(row.p95) if row.p95 is not None else None,
        },
        "spend_this_month_usd": _usd(spend_month),
    }


# ============================ teams + keys ============================
async def _team_spend_map(db: AsyncSession) -> dict:
    rows = await db.execute(
        select(RequestLog.team_id, func.sum(RequestLog.cost_micros))
        .where(RequestLog.created_at >= _month_start())
        .group_by(RequestLog.team_id)
    )
    return {tid: total for tid, total in rows.all()}


def _team_out(team: Team, spent_micros: int, key_count: int) -> dict:
    b = team.budget
    return {
        "id": str(team.id),
        "name": team.name,
        "status": team.status,
        "rpm_limit": team.rpm_limit,
        "tpm_limit": team.tpm_limit,
        "monthly_budget_usd": _usd(b.limit_micros) if b and b.enabled else None,
        "spent_this_month_usd": _usd(spent_micros),
        "active_keys": key_count,
        "created_at": team.created_at.isoformat() if team.created_at else None,
    }


@router.get("/teams")
async def list_teams(admin: AdminContext = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    teams = (await db.scalars(select(Team).options(selectinload(Team.budget)).order_by(Team.name))).all()
    spend = await _team_spend_map(db)
    key_counts = dict(
        (await db.execute(
            select(ApiKey.team_id, func.count()).where(ApiKey.status == "active").group_by(ApiKey.team_id)
        )).all()
    )
    return {"teams": [_team_out(t, spend.get(t.id, 0), key_counts.get(t.id, 0)) for t in teams]}


@router.post("/teams", status_code=201)
async def create_team(body: TeamCreate, admin: AdminContext = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    if await db.scalar(select(Team).where(Team.name == body.name)):
        raise GatewayError(409, "team_exists", "A team with this name already exists")
    team = Team(name=body.name, rpm_limit=body.rpm_limit, tpm_limit=body.tpm_limit)
    if body.monthly_budget_usd is not None:
        team.budget = TeamBudget(limit_micros=round(body.monthly_budget_usd * 1_000_000))
    db.add(team)
    await db.flush()
    await _audit(db, admin, "team.create", "team", team.id, f"name={team.name}")
    await db.commit()
    await db.refresh(team, ["budget"])
    return _team_out(team, 0, 0)


@router.patch("/teams/{team_id}")
async def update_team(team_id: uuid.UUID, body: TeamUpdate, admin: AdminContext = Depends(require_admin),
                      db: AsyncSession = Depends(get_db)):
    team = await db.scalar(select(Team).where(Team.id == team_id).options(selectinload(Team.budget)))
    if team is None:
        raise GatewayError(404, "not_found", "Team not found")
    changes = body.model_dump(exclude_none=True)
    for field in ("rpm_limit", "tpm_limit", "status"):
        if field in changes:
            setattr(team, field, changes[field])
    if "monthly_budget_usd" in changes:
        micros = round(changes["monthly_budget_usd"] * 1_000_000)
        if team.budget:
            team.budget.limit_micros = micros
            team.budget.enabled = True
        else:
            team.budget = TeamBudget(limit_micros=micros)
    await _audit(db, admin, "team.update", "team", team.id, ", ".join(f"{k}={v}" for k, v in changes.items()))
    await db.commit()
    spend = (await _team_spend_map(db)).get(team.id, 0)
    keys = await db.scalar(select(func.count()).where(ApiKey.team_id == team.id, ApiKey.status == "active"))
    return _team_out(team, spend, keys)


@router.get("/teams/{team_id}/keys")
async def list_keys(team_id: uuid.UUID, admin: AdminContext = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    keys = (await db.scalars(select(ApiKey).where(ApiKey.team_id == team_id).order_by(ApiKey.created_at.desc()))).all()
    return {
        "keys": [
            {
                "id": str(k.id), "name": k.name, "prefix": k.key_prefix, "status": k.status,
                "created_at": k.created_at.isoformat() if k.created_at else None,
                "revoked_at": k.revoked_at.isoformat() if k.revoked_at else None,
            }
            for k in keys
        ]
    }


@router.post("/teams/{team_id}/keys", status_code=201)
async def create_key(team_id: uuid.UUID, body: KeyCreate, admin: AdminContext = Depends(require_admin),
                     db: AsyncSession = Depends(get_db)):
    if await db.get(Team, team_id) is None:
        raise GatewayError(404, "not_found", "Team not found")
    raw, prefix, key_hash = generate_api_key()
    key = ApiKey(team_id=team_id, name=body.name, key_prefix=prefix, key_hash=key_hash)
    db.add(key)
    await db.flush()
    await _audit(db, admin, "key.create", "api_key", key.id, f"name={body.name} prefix={prefix}")
    await db.commit()
    # The ONLY time the raw key is ever returned
    return {"id": str(key.id), "name": key.name, "prefix": prefix, "api_key": raw}


@router.post("/keys/{key_id}/revoke")
async def revoke_key(key_id: uuid.UUID, admin: AdminContext = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    key = await db.get(ApiKey, key_id)
    if key is None:
        raise GatewayError(404, "not_found", "Key not found")
    if key.status != "revoked":
        key.status = "revoked"
        key.revoked_at = datetime.now(timezone.utc)
        await _audit(db, admin, "key.revoke", "api_key", key.id, f"prefix={key.key_prefix}")
        await db.commit()
    return {"id": str(key.id), "status": key.status}


# ============================ providers ============================
@router.get("/providers")
async def list_providers(admin: AdminContext = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    providers = (await db.scalars(select(Provider).order_by(Provider.name))).all()
    deps = (await db.scalars(select(ModelDeployment).order_by(ModelDeployment.name))).all()
    hints = dict(
        (await db.execute(
            select(ProviderCredential.provider_id, ProviderCredential.key_hint)
            .where(ProviderCredential.is_active.is_(True))
        )).all()
    )
    prices = {
        p.deployment_id: p
        for p in (await db.scalars(select(ModelPricing).where(ModelPricing.effective_to.is_(None)))).all()
    }
    out = []
    for p in providers:
        adapter = get_adapter(p.name)
        out.append({
            "name": p.name,
            "base_url": p.base_url,
            "enabled": p.enabled,
            "requires_api_key": bool(adapter and adapter.requires_api_key),
            "api_key_hint": hints.get(p.id),
            "deployments": [
                {
                    "id": str(d.id),
                    "name": d.name,
                    "provider_model": d.provider_model,
                    "enabled": d.enabled,
                    "timeout_ms": d.timeout_ms,
                    "circuit": await breaker.get_state(d.id),
                    "price_input_per_mtok_usd": _usd(prices[d.id].input_per_mtok_micros) if d.id in prices else None,
                    "price_output_per_mtok_usd": _usd(prices[d.id].output_per_mtok_micros) if d.id in prices else None,
                }
                for d in deps if d.provider_id == p.id
            ],
        })
    return {"providers": out}


@router.put("/providers/{name}/key")
async def set_provider_key(name: str, body: ProviderKeyUpdate, admin: AdminContext = Depends(require_admin),
                           db: AsyncSession = Depends(get_db)):
    provider = await db.scalar(select(Provider).where(Provider.name == name))
    if provider is None:
        raise GatewayError(404, "not_found", "Provider not found - enable it in providers.yaml and run sync_config")
    key = body.api_key.strip()
    await db.execute(update(ProviderCredential).where(ProviderCredential.provider_id == provider.id).values(is_active=False))
    db.add(ProviderCredential(provider_id=provider.id, encrypted_key=encrypt_secret(key), key_hint=f"...{key[-4:]}"))
    await _audit(db, admin, "provider.key_set", "provider", provider.id, f"provider={name} hint=...{key[-4:]}")
    await db.commit()
    return {"provider": name, "api_key_hint": f"...{key[-4:]}"}


@router.post("/deployments/{deployment_id}/circuit/reset")
async def reset_circuit(deployment_id: uuid.UUID, admin: AdminContext = Depends(require_admin),
                        db: AsyncSession = Depends(get_db)):
    dep = await db.get(ModelDeployment, deployment_id)
    if dep is None:
        raise GatewayError(404, "not_found", "Deployment not found")
    await breaker.reset(dep.id)
    await _audit(db, admin, "circuit.reset", "deployment", dep.id, f"deployment={dep.name}")
    await db.commit()
    return {"deployment": dep.name, "circuit": "closed"}


# ============================ usage + logs ============================
@router.get("/usage")
async def usage(days: int = Query(14, ge=1, le=90), admin: AdminContext = Depends(require_admin),
                db: AsyncSession = Depends(get_db)):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    day = cast(RequestLog.created_at, Date)
    daily = await db.execute(
        select(
            day.label("day"),
            func.count().label("requests"),
            func.count().filter(RequestLog.status == "error").label("errors"),
            func.count().filter(RequestLog.status == "rejected").label("rejected"),
            func.count().filter(RequestLog.fallback_used.is_(True)).label("fallbacks"),
            func.coalesce(func.sum(RequestLog.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(RequestLog.output_tokens), 0).label("output_tokens"),
            func.coalesce(func.sum(RequestLog.cost_micros), 0).label("cost"),
        ).where(RequestLog.created_at >= since).group_by(day).order_by(day)
    )
    by_team = await db.execute(
        select(Team.name, func.count(), func.coalesce(func.sum(RequestLog.cost_micros), 0))
        .join(Team, Team.id == RequestLog.team_id)
        .where(RequestLog.created_at >= since).group_by(Team.name).order_by(Team.name)
    )
    by_deployment = await db.execute(
        select(ModelDeployment.name, func.count(), func.coalesce(func.sum(RequestLog.cost_micros), 0),
               func.coalesce(func.sum(RequestLog.input_tokens + RequestLog.output_tokens), 0))
        .join(ModelDeployment, ModelDeployment.id == RequestLog.final_deployment_id)
        .where(RequestLog.created_at >= since).group_by(ModelDeployment.name).order_by(ModelDeployment.name)
    )
    return {
        "days": days,
        "daily": [
            {"day": r.day.isoformat(), "requests": r.requests, "errors": r.errors, "rejected": r.rejected,
             "fallbacks": r.fallbacks, "input_tokens": int(r.input_tokens), "output_tokens": int(r.output_tokens),
             "cost_usd": _usd(r.cost)}
            for r in daily.all()
        ],
        "by_team": [{"team": n, "requests": c, "cost_usd": _usd(cost)} for n, c, cost in by_team.all()],
        "by_deployment": [
            {"deployment": n, "requests": c, "cost_usd": _usd(cost), "tokens": int(t)} for n, c, cost, t in by_deployment.all()
        ],
    }


@router.get("/logs")
async def logs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    status: str | None = Query(None, pattern=r"^(success|error|rejected)$"),
    team_id: uuid.UUID | None = None,
    admin: AdminContext = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    q = select(RequestLog).options(selectinload(RequestLog.attempts))
    conds = []
    if status:
        conds.append(RequestLog.status == status)
    if team_id:
        conds.append(RequestLog.team_id == team_id)
    if conds:
        q = q.where(and_(*conds))
    total = await db.scalar(select(func.count()).select_from(RequestLog).where(*conds)) if conds else \
        await db.scalar(select(func.count()).select_from(RequestLog))
    rows = (await db.scalars(q.order_by(RequestLog.created_at.desc()).limit(limit).offset(offset))).all()

    team_names = dict((await db.execute(select(Team.id, Team.name))).all())
    dep_names = dict((await db.execute(select(ModelDeployment.id, ModelDeployment.name))).all())
    return {
        "total": total,
        "logs": [
            {
                "id": str(r.id),
                "created_at": r.created_at.isoformat(),
                "team": team_names.get(r.team_id),
                "model": r.requested_model,
                "served_by": dep_names.get(r.final_deployment_id),
                "status": r.status,
                "http_status": r.http_status,
                "error_code": r.error_code,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "cost_usd": _usd(r.cost_micros),
                "latency_ms": r.latency_ms,
                "fallback_used": r.fallback_used,
                "attempts": [
                    {"deployment": dep_names.get(a.deployment_id), "attempt_no": a.attempt_no, "outcome": a.outcome,
                     "error_class": a.error_class, "latency_ms": a.latency_ms}
                    for a in sorted(r.attempts, key=lambda a: a.created_at)
                ],
            }
            for r in rows
        ],
    }


@router.get("/audit")
async def audit(limit: int = Query(50, ge=1, le=200), admin: AdminContext = Depends(require_admin),
                db: AsyncSession = Depends(get_db)):
    rows = await db.execute(
        select(AuditLog, AdminUser.email).join(AdminUser, AdminUser.id == AuditLog.admin_user_id, isouter=True)
        .order_by(AuditLog.created_at.desc()).limit(limit)
    )
    return {
        "entries": [
            {"at": a.created_at.isoformat(), "admin": email, "action": a.action, "entity": a.entity,
             "entity_id": a.entity_id, "details": a.details}
            for a, email in rows.all()
        ]
    }
