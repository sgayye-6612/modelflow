"""
Distributed token-bucket rate limiting in Redis.

Each team has TWO buckets:
  rpm - requests per minute   (each request takes 1)
  tpm - tokens per minute     (each request takes its estimated tokens)
Buckets refill continuously (capacity / 60 seconds).

The whole check runs as ONE Lua script inside Redis, so it is atomic:
10 gateway containers can hit the same bucket at the same time without race conditions.
"""
import math
import uuid
from dataclasses import dataclass

from app.core.redis import redis_client

TOKEN_BUCKET_LUA = """
local rpm_cap   = tonumber(ARGV[1])
local tpm_cap   = tonumber(ARGV[2])
local need_tok  = tonumber(ARGV[3])

-- Use Redis's own clock so every gateway instance agrees on "now"
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)

local function refill(key, cap)
  local data = redis.call('HMGET', key, 'tokens', 'ts')
  local tokens = tonumber(data[1])
  local ts = tonumber(data[2])
  if tokens == nil then
    return cap                      -- new bucket starts full
  end
  local rate = cap / 60000          -- tokens per millisecond
  return math.min(cap, tokens + math.max(0, now - ts) * rate)
end

local rpm_tokens = refill(KEYS[1], rpm_cap)
local tpm_tokens = refill(KEYS[2], tpm_cap)

local allowed = 1
local retry_ms = 0
if rpm_tokens < 1 then
  allowed = 0
  retry_ms = math.max(retry_ms, math.ceil((1 - rpm_tokens) / (rpm_cap / 60000)))
end
if tpm_tokens < need_tok then
  allowed = 0
  retry_ms = math.max(retry_ms, math.ceil((need_tok - tpm_tokens) / (tpm_cap / 60000)))
end

-- Only take tokens when BOTH buckets allow it
if allowed == 1 then
  rpm_tokens = rpm_tokens - 1
  tpm_tokens = tpm_tokens - need_tok
end

redis.call('HSET', KEYS[1], 'tokens', rpm_tokens, 'ts', now)
redis.call('HSET', KEYS[2], 'tokens', tpm_tokens, 'ts', now)
redis.call('PEXPIRE', KEYS[1], 120000)
redis.call('PEXPIRE', KEYS[2], 120000)

return {allowed, retry_ms, math.floor(rpm_tokens), math.floor(tpm_tokens)}
"""

_script = redis_client.register_script(TOKEN_BUCKET_LUA)


@dataclass
class RateLimitResult:
    allowed: bool
    retry_after_s: int
    rpm_remaining: int
    tpm_remaining: int


async def check_rate_limit(
    team_id: uuid.UUID, rpm_limit: int, tpm_limit: int, tokens_needed: int
) -> RateLimitResult:
    # {team_id} in braces = Redis "hash tag": both keys land on the same Redis Cluster node
    keys = [f"rl:{{{team_id}}}:rpm", f"rl:{{{team_id}}}:tpm"]
    allowed, retry_ms, rpm_left, tpm_left = await _script(
        keys=keys, args=[rpm_limit, tpm_limit, tokens_needed]
    )
    return RateLimitResult(
        allowed=bool(allowed),
        retry_after_s=max(1, math.ceil(int(retry_ms) / 1000)) if not allowed else 0,
        rpm_remaining=int(rpm_left),
        tpm_remaining=int(tpm_left),
    )
