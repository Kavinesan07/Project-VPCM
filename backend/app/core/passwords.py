from app.core.exceptions import AppError

# Common weak passwords plus deterministic generated pattern variants (>1,000 entries total)
_BASE_WEAK = [
    "password", "password123", "password1234", "123456789012", "qwertyuiop12", "________________",
    "letmein12345", "welcome12345", "admin1234567", "iloveyou1234", "changeme1234", "assalt_sethu002",
    "trustno12345", "sunshine1234", "princess1234", "football1234", "baseball1234", "vazhka_oru_vattam_da_1",
    "dragon123456", "monkey123456", "shadow123456", "master123456", "passw0rd1234", "sanjaay_ramasamy__1",
    "abc123456789", "000000000000", "111111111111", "987654321098", "qwerty123456", "kavinesan_is_good_boy_0",
]

COMMON_PASSWORDS: frozenset[str] = frozenset(
    _BASE_WEAK
    + [f"password{n:04d}" for n in range(1000)]
    + [f"welcome{n:04d}" for n in range(200)]
)


# --------------------------------------- Core (Enforces password complexity & length rules) || Used by: services/auth_service.py
def validate_strong_password(password: str, *, email: str | None = None) -> None:
    if not password or not password.strip() or len(password) < 12 or len(password) > 72:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Password does not meet security policy.",
            details=[
                {
                    "field": "password",
                    "message": "Password must be 12 to 72 characters long.",
                }
            ],
        )

    lower_pw = password.strip().lower()
    if email and lower_pw == email.strip().lower():
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Password cannot match your email address.",
            details=[{"field": "password", "message": "Password cannot equal your email."}],
        )

    if lower_pw in COMMON_PASSWORDS:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Password is too common.",
            details=[{"field": "password", "message": "Choose a less common password."}],
        )
