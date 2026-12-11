"""
Circuit breaker per model deployment, shared by ALL gateway instances (state lives in Redis).

  CLOSED    normal. Failures are counted in a rolling window.
  OPEN      too many failures -> skip this deployment entirely for a cooldown period
            (no point waiting 5 s for a timeout we already expect).
  HALF_OPEN cooldown over -> exactly ONE "probe" request may try it.
            probe succeeds -> CLOSED.   probe fails -> OPEN again.

Redis keys per deployment:
  cb:{id}:state  hash  {state, opened_at}
  cb:{id}:probe  string, exists while a probe is in flight (auto-expires)
  cb:{id}:fails  sorted set of failure timestamps (rolling window)
"""
import uuid
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.redis import redis_client

ALLOW_LUA = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local st = redis.call('HGET', KEYS[1], 'state')
if (not st) or st == 'closed' then
  return {1, 0, 'closed'}
end
local opened = tonumber(redis.call('HGET', KEYS[1], 'opened_at') or '0')
if st == 'open' and (now - opened) < tonumber(ARGV[1]) then
  return {0, 0, 'open'}
end
-- cooldown is over: let exactly ONE probe through (SET NX = only the first caller wins)
if redis.call('SET', KEYS[2], '1', 'NX', 'PX', ARGV[2]) then
  redis.call('HSET', KEYS[1], 'state', 'half_open')
  return {1, 1, 'half_open'}
end
return {0, 0, st}
"""

REPORT_LUA = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)

if ARGV[1] == '1' then  -- success
  local st = redis.call('HGET', KEYS[1], 'state')
  if st and st ~= 'closed' then
    redis.call('DEL', KEYS[1], KEYS[2], KEYS[3])
    return 'closed'
  end
  return 'closed'
end

-- failure
redis.call('ZADD', KEYS[3], now, ARGV[4])
redis.call('ZREMRANGEBYSCORE', KEYS[3], '-inf', now - tonumber(ARGV[3]))
redis.call('PEXPIRE', KEYS[3], ARGV[3])
local st = redis.call('HGET', KEYS[1], 'state') or 'closed'
if st == 'half_open' or redis.call('ZCARD', KEYS[3]) >= tonumber(ARGV[2]) then
  redis.call('HSET', KEYS[1], 'state', 'open', 'opened_at', now)
  redis.call('DEL', KEYS[2])
  return 'open'
end
return st
"""

_allow = redis_client.register_script(ALLOW_LUA)
_report = redis_client.register_script(REPORT_LUA)


@dataclass
class BreakerDecision:
    allowed: bool
    is_probe: bool
    state: str


def _keys(deployment_id: uuid.UUID) -> list[str]:
    tag = f"{{{deployment_id}}}"
    return [f"cb:{tag}:state", f"cb:{tag}:probe", f"cb:{tag}:fails"]


async def allow_request(deployment_id: uuid.UUID, probe_ttl_ms: int) -> BreakerDecision:
    s = get_settings()
    allowed, is_probe, state = await _allow(
        keys=_keys(deployment_id)[:2], args=[s.cb_cooldown_s * 1000, probe_ttl_ms]
    )
    return BreakerDecision(bool(allowed), bool(is_probe), str(state))


async def record_success(deployment_id: uuid.UUID) -> str:
    return str(await _report(keys=_keys(deployment_id), args=["1", 0, 0, ""]))


async def record_failure(deployment_id: uuid.UUID) -> str:
    s = get_settings()
    return str(
        await _report(
            keys=_keys(deployment_id),
            args=["0", s.cb_failure_threshold, s.cb_window_s * 1000, uuid.uuid4().hex],
        )
    )


async def get_state(deployment_id: uuid.UUID) -> str:
    return await redis_client.hget(_keys(deployment_id)[0], "state") or "closed"


async def reset(deployment_id: uuid.UUID) -> None:
    """Admin action: force a circuit back to CLOSED (e.g. after fixing a provider key)."""
    await redis_client.delete(*_keys(deployment_id))
