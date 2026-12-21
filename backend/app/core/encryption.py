import base64
import hashlib

from app.core.config import settings
from cryptography.fernet import Fernet, InvalidToken


def _get_fernet() -> Fernet:
    raw_key = settings.FIELD_ENCRYPTION_KEY.strip()
    if raw_key:
        return Fernet(raw_key.encode("utf-8"))
    # Deterministic dev/test fallback derived from SECRET_KEY when FIELD_ENCRYPTION_KEY is unset
    derived = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest())
    return Fernet(derived)


def encrypt_bank_account(plain_account: str | None) -> str | None:
    if not plain_account:
        return None
    if plain_account.startswith("gAAAAA"):
        return plain_account
    return _get_fernet().encrypt(plain_account.encode("utf-8")).decode("utf-8")


def decrypt_bank_account(stored_value: str | None) -> str | None:
    if not stored_value:
        return None
    if not stored_value.startswith("gAAAAA"):
        return stored_value
    try:
        return _get_fernet().decrypt(stored_value.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return None


def is_encrypted_bank_value(stored_value: str | None) -> bool:
    return bool(stored_value and stored_value.startswith("gAAAAA"))
