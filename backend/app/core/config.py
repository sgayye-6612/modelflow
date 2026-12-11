from functools import lru_cache
from pathlib import Path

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


@lru_cache
def get_settings() -> Settings:
    """Load settings once and reuse them (lru_cache = remember the result)."""
    return Settings()