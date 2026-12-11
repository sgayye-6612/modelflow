"""
Encrypt / decrypt provider API keys before they touch the database.
Fernet = AES encryption + a tamper check. Without MASTER_ENCRYPTION_KEY the stored values are useless.
"""
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

_fernet = Fernet(get_settings().master_encryption_key.encode())


def encrypt_secret(plain: str) -> str:
    return _fernet.encrypt(plain.encode()).decode()


def decrypt_secret(token: str) -> str | None:
    """Returns None if the value can't be decrypted (e.g. master key was changed)."""
    try:
        return _fernet.decrypt(token.encode()).decode()
    except InvalidToken:
        return None
