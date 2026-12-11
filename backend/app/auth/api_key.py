from dataclasses import dataclass
from datetime import datetime, timezone
import uuid

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import GatewayError
from app.core.security import hash_api_key
from app.db.models import ApiKey, Team
from app.db.session import get_db

# auto_error=False -> we return OUR error format instead of FastAPI's default
bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class AuthContext:
    team_id: uuid.UUID
    team_name: str
    api_key_id: uuid.UUID
    rpm_limit: int
    tpm_limit: int


async def require_api_key(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> AuthContext:
    if creds is None or not creds.credentials:
        raise GatewayError(401, "missing_api_key", "Provide 'Authorization: Bearer <key>'")

    key_hash = hash_api_key(creds.credentials)
    row = (
        await db.execute(
            select(ApiKey, Team).join(Team, Team.id == ApiKey.team_id).where(ApiKey.key_hash == key_hash)
        )
    ).first()

    # Same message for "unknown" and "revoked": don't tell attackers which keys exist
    if row is None:
        raise GatewayError(401, "invalid_api_key", "Invalid API key")
    api_key, team = row
    if api_key.status != "active":
        raise GatewayError(401, "invalid_api_key", "Invalid API key")
    if api_key.expires_at and api_key.expires_at < datetime.now(timezone.utc):
        raise GatewayError(401, "invalid_api_key", "API key expired")
    if team.status != "active":
        raise GatewayError(403, "team_suspended", "Team is suspended")

    return AuthContext(
        team_id=team.id,
        team_name=team.name,
        api_key_id=api_key.id,
        rpm_limit=team.rpm_limit,
        tpm_limit=team.tpm_limit,
    )
