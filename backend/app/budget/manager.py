"""
Team budgets with RESERVATIONS, so concurrent requests can never overspend.

  1. reserve(): before calling the AI, hold the WORST-CASE cost
               (estimated input tokens + max_tokens, at the most expensive model in the chain).
               Rejected if  spent + all current holds + this hold  > limit.
  2. settle():  after the call, remove the hold and add the REAL cost.
               On failure we settle with 0, which simply releases the hold.

Holds expire automatically (HOLD_TTL_MS) - if a gateway container crashes mid-request,
its hold disappears by itself instead of blocking the budget forever.

Redis keys (per team, per calendar month, UTC):
  budget:{team:YYYY-MM}:spent   integer micro-dollars actually spent
  budget:{team:YYYY-MM}:holds   sorted set  request_id -> expiry time
  budget:{team:YYYY-MM}:amounts hash        request_id -> held micro-dollars
"""
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import redis_client
from app.db.models import RequestLog, TeamBudget

HOLD_TTL_MS = 5 * 60 * 1000  # longer than any request can take
SPENT_KEY_TTL_S = 40 * 24 * 3600  # a bit longer than a month

RESERVE_LUA = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)

-- 1. drop holds whose owners died (expired)
local expired = redis.call('ZRANGEBYSCORE', KEYS[2], '-inf', now)
for _, id in ipairs(expired) do
  redis.call('ZREM', KEYS[2], id)
  redis.call('HDEL', KEYS[3], id)
end

-- 2. total of the holds still active
local held = 0
for _, v in ipairs(redis.call('HVALS', KEYS[3])) do
  held = held + tonumber(v)
end

local spent  = tonumber(redis.call('GET', KEYS[1]) or '0')
local limit  = tonumber(ARGV[1])
local amount = tonumber(ARGV[2])

if spent + held + amount > limit then
  return {0, spent, held}
end

redis.call('ZADD', KEYS[2], now + tonumber(ARGV[4]), ARGV[3])
redis.call('HSET', KEYS[3], ARGV[3], amount)
redis.call('PEXPIRE', KEYS[2], tonumber(ARGV[5]) * 1000)
redis.call('PEXPIRE', KEYS[3], tonumber(ARGV[5]) * 1000)
return {1, spent, held + amount}
"""

SETTLE_LUA = """
redis.call('ZREM', KEYS[2], ARGV[1])
redis.call('HDEL', KEYS[3], ARGV[1])
local actual = tonumber(ARGV[2])
if actual > 0 then
  redis.call('INCRBY', KEYS[1], actual)
end
return tonumber(redis.call('GET', KEYS[1]) or '0')
"""

_reserve = redis_client.register_script(RESERVE_LUA)
_settle = redis_client.register_script(SETTLE_LUA)


@dataclass
class BudgetHold:
    team_id: uuid.UUID
    month: str
    hold_id: str
    limit_micros: int
    spent_micros: int  # spent before this request


def _month(now: datetime) -> str:
    return now.strftime("%Y-%m")


def _keys(team_id: uuid.UUID, month: str) -> list[str]:
    tag = f"{{{team_id}:{month}}}"  # Redis Cluster hash tag: all 3 keys on one node
    return [f"budget:{tag}:spent", f"budget:{tag}:holds", f"budget:{tag}:amounts"]


async def _ensure_spent_loaded(db: AsyncSession, team_id: uuid.UUID, now: datetime) -> None:
    """First request of the month (or after a Redis restart): load real spend from Postgres."""
    spent_key = _keys(team_id, _month(now))[0]
    if await redis_client.exists(spent_key):
        return
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = await db.scalar(
        select(func.coalesce(func.sum(RequestLog.cost_micros), 0)).where(
            RequestLog.team_id == team_id, RequestLog.created_at >= month_start
        )
    )
    # nx=True: if another container already loaded it, don't overwrite
    await redis_client.set(spent_key, int(total), nx=True, ex=SPENT_KEY_TTL_S)


async def reserve_budget(
    db: AsyncSession, team_id: uuid.UUID, hold_id: str, amount_micros: int
) -> tuple[bool, BudgetHold | None]:
    """Returns (allowed, hold). hold is None when the team has no budget configured."""
    budget = await db.scalar(
        select(TeamBudget).where(TeamBudget.team_id == team_id, TeamBudget.enabled.is_(True))
    )
    if budget is None:
        return True, None

    now = datetime.now(timezone.utc)
    await _ensure_spent_loaded(db, team_id, now)
    month = _month(now)
    allowed, spent, _held = await _reserve(
        keys=_keys(team_id, month),
        args=[budget.limit_micros, amount_micros, hold_id, HOLD_TTL_MS, SPENT_KEY_TTL_S],
    )
    hold = BudgetHold(team_id, month, hold_id, budget.limit_micros, int(spent))
    return bool(allowed), hold


async def settle_budget(hold: BudgetHold | None, actual_micros: int) -> int | None:
    """Release the hold and record the real cost. Returns the remaining budget (micros)."""
    if hold is None:
        return None
    spent = await _settle(keys=_keys(hold.team_id, hold.month), args=[hold.hold_id, actual_micros])
    return hold.limit_micros - int(spent)
