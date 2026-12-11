import uuid
from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ModelPricing


async def get_current_price(db: AsyncSession, deployment_id: uuid.UUID) -> ModelPricing | None:
    now = datetime.now(timezone.utc)
    return await db.scalar(
        select(ModelPricing)
        .where(
            ModelPricing.deployment_id == deployment_id,
            ModelPricing.effective_from <= now,
            or_(ModelPricing.effective_to.is_(None), ModelPricing.effective_to > now),
        )
        .order_by(ModelPricing.effective_from.desc())
        .limit(1)
    )


def calculate_cost_micros(price: ModelPricing | None, input_tokens: int, output_tokens: int) -> int:
    """Prices are per 1M tokens. Round UP so we never under-count spend."""
    if price is None:
        return 0
    total = input_tokens * price.input_per_mtok_micros + output_tokens * price.output_per_mtok_micros
    return (total + 999_999) // 1_000_000
