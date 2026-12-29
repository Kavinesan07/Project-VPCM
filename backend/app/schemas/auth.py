from decimal import Decimal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.common import (
    ORMResponseModel,
    StrictRequestModel,
    TrimmedName,
    strip_and_check_len,
)


# ------------------------------- Routes: POST /api/v1/auth/register-vendor [CREATE]; POST /api/v2/auth/register-vendor [CREATE]
class VendorRegisterRequest(StrictRequestModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72)
    legal_name: TrimmedName

    @field_validator("email", mode="after")
    @classmethod
    def lowercase_email(cls, v: EmailStr) -> str:
        return str(v).lower()

    @field_validator("password")
    @classmethod   
    def reject_blank_password(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Password cannot be whitespace only.")
        return v


# ------------------------------- Routes: POST /api/v1/auth/register-vendor [CREATE]; POST /api/v2/auth/register-vendor [CREATE]
class VendorRegisterResponse(ORMResponseModel):
    user_id: int
    vendor_id: int
    email: EmailStr
    role: str
    legal_name: str
    vendor_status: str
    email_verified: bool = True
    verification_token: str | None = None


# ------------------------------------------------------------------------------------- Routes: POST /api/v1/auth/login [ACTION]
class LoginRequest(StrictRequestModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=72)

    @field_validator("email", mode="after")
    @classmethod
    def lowercase_email(cls, v: EmailStr) -> str:
        return str(v).lower()

    @field_validator("password")
    @classmethod
    def reject_blank_password(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Password cannot be empty or whitespace only.")
        return v


# ----------------------------------------------------------------------------- Routes: POST /api/v1/auth/accept-invite [CREATE]
class AcceptInviteRequest(StrictRequestModel):
    token: str = Field(..., min_length=10, max_length=200)
    full_name: str
    password: str = Field(..., min_length=12, max_length=72)

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "full_name", 2, 150)
        assert cleaned is not None
        return cleaned


# ------------------------------------------------------------------------------ Routes: POST /api/v1/auth/verify-email [ACTION]
class VerifyEmailRequest(StrictRequestModel):
    token: str = Field(..., min_length=10, max_length=200)


# --------------------------------------------------------------------------- Routes: POST /api/v1/auth/change-password [ACTION]
class ChangePasswordRequest(StrictRequestModel):
    current_password: str = Field(..., min_length=1, max_length=72)
    new_password: str = Field(..., min_length=12, max_length=72)


# ------------------------ Routes: POST /api/v1/admin/users [CREATE]; PATCH /api/v1/admin/users/{user_id} [UPDATE]; POST /api/v1/auth/verify-email [ACTION]; +1 more
class UserOut(ORMResponseModel):
    id: int
    email: EmailStr
    full_name: str | None = None
    role: str
    roles: list[str] = Field(default_factory=list)
    vendor_id: int | None = None
    member_role: str | None = None
    is_active: bool
    email_verified: bool = True
    must_change_password: bool = False
    approval_limit: Decimal | None = None


# ------------------------ Routes: POST /api/v1/auth/accept-invite [CREATE]; POST /api/v1/auth/login [ACTION]; POST /api/v1/auth/refresh [ACTION]
class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut
