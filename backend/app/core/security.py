from datetime import UTC, datetime, timedelta

from jose import JWTError, jwt
from pwdlib import PasswordHash
from pwdlib.hashers.bcrypt import BcryptHasher

from app.core.config import settings

_password_hasher = PasswordHash((BcryptHasher(),))


# ------------------------ Core (Hashes plain password with bcrypt) || Used by: seed.py, services/admin_service.py, services/auth_service.py
def hash_password(plain_password: str) -> str:
    return _password_hasher.hash(plain_password)


# -------------------------------- Core (Verifies plain password against stored bcrypt hash) || Used by: services/auth_service.py
def verify_password(plain_password: str, password_hash: str) -> bool:
    return _password_hasher.verify(plain_password, password_hash)


# -------------------------------- Core (Signs HS256 JWT access token with sub, iat & exp) || Used by: services/auth_service.py
def create_access_token(user_id: int) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),  
        "iat": now,
        "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


# ----------------------------------------- Core (Validates and decodes Bearer JWT access token) || Used by: core/dependencies.py
def decode_access_token(token: str) -> int | None:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        sub = payload.get("sub")
        return int(sub) if sub is not None else None
    except (JWTError, ValueError):
        return None
