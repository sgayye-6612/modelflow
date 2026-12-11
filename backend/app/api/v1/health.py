"""GET /v1/health/providers - circuit-breaker state of every deployment (needs an API key)."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.api_key import AuthContext, require_api_key
from app.circuit_breaker.breaker import get_state
from app.db.models import ModelDeployment
from app.db.session import get_db

router = APIRouter()


@router.get("/v1/health/providers")
async def provider_health(
    auth: AuthContext = Depends(require_api_key), db: AsyncSession = Depends(get_db)
):
    deps = (
        await db.scalars(
            select(ModelDeployment)
            .where(ModelDeployment.enabled.is_(True))
            .options(selectinload(ModelDeployment.provider))
            .order_by(ModelDeployment.name)
        )
    ).all()
    return {
        "deployments": [
            {"name": d.name, "provider": d.provider.name, "circuit": await get_state(d.id)}
            for d in deps
            if d.provider.enabled
        ]
    }
