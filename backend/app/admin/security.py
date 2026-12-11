"""
Admin authentication: bcrypt-hashed passwords + short-lived signed JWT tokens.

The Next.js dashboard keeps the token in an httpOnly cookie (JavaScript in the browser
can't read it) and forwards it to these endpoints from its server side.
"""
import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import GatewayError
from app.db.models import AdminUser
from app.db.session import get_db

_bearer = HTTPBearer(auto_error=False)
ALGORITHM = "HS256"


def _secret() -> str:
    s = get_settings()
    if s.admin_jwt_secret:
        return s.admin_jwt_secret
    return hashlib.sha256(f"admin-jwt:{s.master_encryption_key}".encode()).hexdigest()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        return False


def create_token(admin: AdminUser) -> tuple[str, datetime]:
    expires = datetime.now(timezone.utc) + timedelta(minutes=get_settings().admin_token_minutes)
    token = jwt.encode(
        {"sub": str(admin.id), "email": admin.email, "role": admin.role, "exp": expires},
        _secret(),
        algorithm=ALGORITHM,
    )
    return token, expires


@dataclass
class AdminContext:
    id: uuid.UUID
    email: str


async def require_admin(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> AdminContext:
    if creds is None:
        raise GatewayError(401, "not_authenticated", "Admin login required")
    try:
        payload = jwt.decode(creds.credentials, _secret(), algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise GatewayError(401, "session_expired", "Session expired, please log in again")
    except jwt.InvalidTokenError:
        raise GatewayError(401, "not_authenticated", "Invalid session")

    admin = await db.get(AdminUser, uuid.UUID(payload["sub"]))
    if admin is None or not admin.is_active:  # deactivated admins lose access immediately
        raise GatewayError(401, "not_authenticated", "Invalid session")
    return AdminContext(id=admin.id, email=admin.email)
