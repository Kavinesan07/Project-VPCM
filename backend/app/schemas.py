from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

TrimmedName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]


class StrictRequestModel(BaseModel):
    """Base for all incoming JSON request bodies (rejects unknown fields -> 422)."""

    model_config = ConfigDict(extra="forbid")


class ORMResponseModel(BaseModel):
    """Base for outgoing responses mapped from SQLAlchemy models."""

    model_config = ConfigDict(from_attributes=True)
#--------------------------------------------------------------------------login 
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

#---------------------------------------------------------------------------sign-up
class VendorRegisterResponse(ORMResponseModel):
    user_id: int
    vendor_id: int
    email: EmailStr
    role: str
    legal_name: str
    vendor_status: str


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

#------------------------------------------------------- return 
class UserOut(ORMResponseModel):
    id: int
    email: EmailStr
    full_name: str | None = None
    role: str
    vendor_id: int | None = None
    is_active: bool
    approval_limit: Decimal | None = None
#------------------------------------------------------login token

class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut
