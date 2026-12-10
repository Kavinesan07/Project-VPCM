from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

from app.core.jurisdiction import (
    BANK_ACCOUNT_RE,
    PHONE_E164_RE,
    REGISTRATION_NUMBER_RE,
    TAX_ID_RE,
    mask_bank_account,
)
from app.dbmodel.enums import DocumentDecision, OrganizationType

TrimmedName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]


def _strip_and_check_len(value: str | None, field_name: str, min_len: int, max_len: int) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty or whitespace only.")
    if len(cleaned) < min_len or len(cleaned) > max_len:
        raise ValueError(f"{field_name} must be between {min_len} and {max_len} characters.")
    return cleaned


class StrictRequestModel(BaseModel):
    """Base for all incoming JSON request bodies (rejects unknown fields -> 422)."""

    model_config = ConfigDict(extra="forbid")


class ORMResponseModel(BaseModel):
    """Base for outgoing responses mapped from SQLAlchemy models."""

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------register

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


class VendorRegisterResponse(ORMResponseModel):
    user_id: int
    vendor_id: int
    email: EmailStr
    role: str
    legal_name: str
    vendor_status: str

# -------------------------------------------------------------------------login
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


class UserOut(ORMResponseModel):
    id: int
    email: EmailStr
    full_name: str | None = None
    role: str
    vendor_id: int | None = None
    is_active: bool
    approval_limit: Decimal | None = None


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


# --------------------------------------------------------------------------- vendor verification

class VendorPatchRequest(StrictRequestModel):
    version: int = Field(..., ge=1)
    legal_name: str | None = None
    registration_number: str | None = None
    tax_id: str | None = None
    organization_type: OrganizationType | None = None
    address_line: str | None = None
    city: str | None = None
    contact_name: str | None = None
    business_email: EmailStr | None = None
    phone: str | None = None
    bank_name: str | None = None
    bank_account_number: str | None = None
    declaration_accepted: bool | None = None

    @field_validator("legal_name")
    @classmethod
    def validate_legal_name(cls, v: str | None) -> str | None:
        return _strip_and_check_len(v, "legal_name", 3, 200)

    @field_validator("registration_number")
    @classmethod
    def validate_registration_number(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip().upper()
        if not REGISTRATION_NUMBER_RE.match(cleaned):
            raise ValueError("Must be RC- followed by 6 digits (e.g. RC-123456).")
        return cleaned

    @field_validator("tax_id")
    @classmethod
    def validate_tax_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip().upper()
        if not TAX_ID_RE.match(cleaned):
            raise ValueError("Must be TX followed by 9 digits.")
        return cleaned

    @field_validator("address_line")
    @classmethod
    def validate_address_line(cls, v: str | None) -> str | None:
        return _strip_and_check_len(v, "address_line", 5, 200)

    @field_validator("city")
    @classmethod
    def validate_city(cls, v: str | None) -> str | None:
        return _strip_and_check_len(v, "city", 2, 100)

    @field_validator("contact_name")
    @classmethod
    def validate_contact_name(cls, v: str | None) -> str | None:
        return _strip_and_check_len(v, "contact_name", 3, 100)

    @field_validator("business_email", mode="after")
    @classmethod
    def lowercase_business_email(cls, v: EmailStr | None) -> str | None:
        return str(v).lower() if v is not None else None

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not PHONE_E164_RE.match(cleaned):
            raise ValueError("Phone must be in E.164 format (e.g. +15551234567).")
        return cleaned

    @field_validator("bank_name")
    @classmethod
    def validate_bank_name(cls, v: str | None) -> str | None:
        return _strip_and_check_len(v, "bank_name", 3, 100)

    @field_validator("bank_account_number")
    @classmethod
    def validate_bank_account(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not BANK_ACCOUNT_RE.match(cleaned):
            raise ValueError("Bank account number must be 8 to 20 digits.")
        return cleaned


class VendorDocumentOut(ORMResponseModel):
    id: int
    vendor_id: int
    document_type: str
    original_filename: str
    content_type: str
    file_size: int
    is_current: bool
    decision: str | None = None
    decision_comment: str | None = None
    decided_by: int | None = None
    decided_at: datetime | None = None
    created_at: datetime


class VendorOut(ORMResponseModel):
    id: int
    legal_name: str
    registration_number: str | None = None
    tax_id: str | None = None
    organization_type: str | None = None
    address_line: str | None = None
    city: str | None = None
    contact_name: str | None = None
    business_email: str | None = None
    phone: str | None = None
    bank_name: str | None = None
    bank_account_number: str | None = None
    declaration_accepted: bool
    declaration_version: str | None = None
    declaration_accepted_at: datetime | None = None
    status: str
    verifier_id: int | None = None
    review_comment: str | None = None
    version: int
    submitted_at: datetime | None = None
    verified_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    documents: list[VendorDocumentOut] = Field(default_factory=list)

    @field_validator("bank_account_number", mode="before")
    @classmethod
    def mask_bank_number(cls, v: str | None) -> str | None:
        return mask_bank_account(v)


class VendorListItemOut(ORMResponseModel):
    id: int
    legal_name: str
    registration_number: str | None = None
    tax_id: str | None = None
    city: str | None = None
    status: str
    verifier_id: int | None = None
    submitted_at: datetime | None = None
    created_at: datetime


class PaginatedVendorsOut(BaseModel):
    items: list[VendorListItemOut]
    total: int
    page: int
    page_size: int


class VendorVersionOut(ORMResponseModel):
    id: int
    vendor_id: int
    version_number: int
    snapshot: dict[str, Any]
    changed_by: int
    created_at: datetime


class DocumentDecisionRequest(StrictRequestModel):
    decision: DocumentDecision
    comment: str | None = None

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, v: str | None) -> str | None:
        return _strip_and_check_len(v, "comment", 10, 500)


class VerificationCommentRequest(StrictRequestModel):
    comment: str

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, v: str) -> str:
        cleaned = _strip_and_check_len(v, "comment", 10, 1000)
        assert cleaned is not None
        return cleaned


class VerificationApproveRequest(StrictRequestModel):
    comment: str | None = None

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, v: str | None) -> str | None:
        return _strip_and_check_len(v, "comment", 10, 1000)
