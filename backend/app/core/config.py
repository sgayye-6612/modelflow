from functools import lru_cache
from pathlib import Path

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py -> core -> app -> backend -> modelflow (where .env lives)
ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_DIR / ".env", extra="ignore")

    app_env: str = "dev"
    log_level: str = "INFO"
    database_url: str
    redis_url: str
    master_encryption_key: str  # encrypts provider API keys stored in the database

    # Circuit breaker (defaults are fine - override in .env if needed)
    cb_failure_threshold: int = 5  # failures ...
    cb_window_s: int = 60  # ... within this many seconds -> OPEN
    cb_cooldown_s: int = 30  # stay OPEN this long, then allow ONE probe request

    # Admin dashboard login tokens. Set ADMIN_JWT_SECRET in production
    # (if empty, one is derived from MASTER_ENCRYPTION_KEY so local dev works out of the box)
    admin_jwt_secret: str = ""
    admin_token_minutes: int = 480  # 8 hours

    # If set, GET /metrics requires "Authorization: Bearer <token>" (use this when the gateway is public)
    metrics_token: str = ""

    # OpenTelemetry tracing (off by default)
    otel_enabled: bool = False
    otel_endpoint: str = "http://localhost:4318/v1/traces"  # Jaeger's OTLP HTTP endpoint

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, url: str) -> str:
        """Accept the URL formats cloud providers give you (e.g. Neon's) and convert to asyncpg's.

        postgres://...  or  postgresql://...?sslmode=require&channel_binding=require
          -> postgresql+asyncpg://...?ssl=require
        """
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                url = "postgresql+asyncpg://" + url[len(prefix):]
        parts = urlsplit(url)
        params = dict(parse_qsl(parts.query))
        if "sslmode" in params:
            mode = params.pop("sslmode")
            if mode != "disable":
                params["ssl"] = "require"
        params.pop("channel_binding", None)  # not supported by asyncpg
        return urlunsplit(parts._replace(query=urlencode(params)))


@lru_cache
def get_settings() -> Settings:
    """Load settings once and reuse them (lru_cache = remember the result)."""
    return Settings()
