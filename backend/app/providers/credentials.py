import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_secret
from app.db.models import ProviderCredential

logger = logging.getLogger("modelflow")


async def get_provider_api_key(db: AsyncSession, provider_id: uuid.UUID) -> str | None:
    """Return the decrypted active key for a provider, or None. Never log the key itself."""
    encrypted = await db.scalar(
        select(ProviderCredential.encrypted_key)
        .where(ProviderCredential.provider_id == provider_id, ProviderCredential.is_active.is_(True))
        .order_by(ProviderCredential.created_at.desc())
        .limit(1)
    )
    if encrypted is None:
        return None
    key = decrypt_secret(encrypted)
    if key is None:
        logger.error("Could not decrypt credential for provider_id=%s (master key changed?)", provider_id)
    return key
