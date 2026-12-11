import hashlib
import secrets

API_KEY_PREFIX = "mf_live_"


def hash_api_key(raw_key: str) -> str:
    """SHA-256 is fine here because our keys are long random strings, not human passwords."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_api_key() -> tuple[str, str, str]:
    """Returns (raw_key, display_prefix, key_hash). Show raw_key to the user ONCE, store only the hash."""
    raw_key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    return raw_key, raw_key[:12], hash_api_key(raw_key)
