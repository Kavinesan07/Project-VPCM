from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.jurisdiction import (
    BANK_ACCOUNT_RE,
    PHONE_E164_RE,
    REGISTRATION_NUMBER_RE,
    TAX_ID_RE,
    mask_bank_account,
)
from app.dbmodel.enums import (
    ChangeRequestType,
    ComplianceFinalDecision,
    ComplianceRecommendationDecision,
    DocumentDecision,
    OrganizationType,
    VendorMemberRole,
)
from app.schemas.common import ORMResponseModel, StrictRequestModel, strip_and_check_len


# ------------------------------------------------------------------------------------ Routes: PATCH /api/v1/vendors/me [UPDATE]
class VendorPatchRequest(StrictRequestModel):
    version: int = Field(..., ge=1)
    change_reason: str | None = None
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

    @field_validator("change_reason")
    @classmethod
    def validate_change_reason(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "change_reason", 3, 200)

    @field_validator("legal_name")
    @classmethod
    def validate_legal_name(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "legal_name", 3, 200)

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
        return strip_and_check_len(v, "address_line", 5, 200)

    @field_validator("city")
    @classmethod
    def validate_city(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "city", 2, 100)

    @field_validator("contact_name")
    @classmethod
    def validate_contact_name(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "contact_name", 3, 100)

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
        return strip_and_check_len(v, "bank_name", 3, 100)

    @field_validator("bank_account_number")
    @classmethod
    def validate_bank_account(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not BANK_ACCOUNT_RE.match(cleaned):
            raise ValueError("Bank account number must be 8 to 20 digits.")
        return cleaned


# ------------------------ Routes: POST /api/v1/vendors/me/documents [CREATE]; POST /api/v1/vendors/{vendor_id}/documents/{doc_id}/decision [ACTION]
class VendorDocumentOut(ORMResponseModel):
    id: int
    vendor_id: int
    document_type: str
    original_filename: str
    content_type: str
    file_size: int
    is_current: bool
    expires_on: date | None = None
    decision: str | None = None
    decision_comment: str | None = None
    decided_by: int | None = None
    decided_at: datetime | None = None
    created_at: datetime


# ------------------------ Routes: GET /api/v1/vendors/me [READ]; PATCH /api/v1/vendors/me [UPDATE]; POST /api/v1/vendors/me/submit [ACTION]; +9 more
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
    compliance_recommendation: str | None = None
    compliance_recommended_by: int | None = None
    compliance_manager_id: int | None = None
    compliance_comment: str | None = None
    status_reason: str | None = None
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


# ----------------------------------------------------------------- Routes (via PaginatedVendorsOut): GET /api/v1/vendors [READ]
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


# ------------------------------------------------------------------------------------------- Routes: GET /api/v1/vendors [READ]
class PaginatedVendorsOut(BaseModel):
    items: list[VendorListItemOut]
    total: int
    page: int
    page_size: int


# ---------------------------------------------------------------------- Routes: GET /api/v1/vendors/{vendor_id}/versions [READ]
class VendorVersionOut(ORMResponseModel):
    id: int
    vendor_id: int
    version_number: int
    snapshot: dict[str, Any]
    change_reason: str | None = None
    changed_by: int
    created_at: datetime


# ------------------------------------------------ Routes: POST /api/v1/vendors/{vendor_id}/documents/{doc_id}/decision [ACTION]
class DocumentDecisionRequest(StrictRequestModel):
    decision: DocumentDecision
    comment: str | None = None
    expires_on: date | None = None

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "comment", 10, 500)


# ------------------------ Routes: POST /api/v1/vendors/{vendor_id}/return [ACTION]; POST /api/v1/vendors/{vendor_id}/reject [ACTION]
class VerificationCommentRequest(StrictRequestModel):
    comment: str

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "comment", 10, 1000)
        assert cleaned is not None
        return cleaned


# -------------------------------------------------------------------- Routes: POST /api/v1/vendors/{vendor_id}/approve [ACTION]
class VerificationApproveRequest(StrictRequestModel):
    comment: str | None = None

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "comment", 10, 1000)


# ------------------------------------------------------------------ Routes: POST /api/v1/vendors/{vendor_id}/recommend [ACTION]
class ComplianceRecommendRequest(StrictRequestModel):
    decision: ComplianceRecommendationDecision
    comment: str

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "comment", 10, 1000)
        assert cleaned is not None
        return cleaned


# ------------------------------------------------------------- Routes: POST /api/v1/vendors/{vendor_id}/final-decision [ACTION]
class ComplianceFinalDecisionRequest(StrictRequestModel):
    decision: ComplianceFinalDecision
    comment: str

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "comment", 10, 1000)
        assert cleaned is not None
        return cleaned


# ------------------------ Routes: POST /api/v1/vendors/{vendor_id}/suspend [ACTION]; POST /api/v1/vendors/{vendor_id}/reinstate [ACTION]
class VendorStatusReasonRequest(StrictRequestModel):
    reason: str

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "reason", 20, 1000)
        assert cleaned is not None
        return cleaned


# ----------------------------------------------------------------------------- Routes: POST /api/v1/vendors/me/members [CREATE]
class VendorMemberInviteRequest(StrictRequestModel):
    email: EmailStr
    member_role: VendorMemberRole = VendorMemberRole.STAFF

    @field_validator("email", mode="after")
    @classmethod
    def lowercase_email(cls, v: EmailStr) -> str:
        return str(v).lower()


# -------------------------------------------------------------------------------- Routes: GET /api/v1/vendors/me/members [READ]
class VendorMemberOut(ORMResponseModel):
    id: int
    vendor_id: int
    user_id: int
    email: str
    full_name: str | None = None
    member_role: str
    is_active: bool
    created_at: datetime


# ----------------------------------------------------------------------------- Routes: POST /api/v1/vendors/me/members [CREATE]
class VendorMemberInviteOut(BaseModel):
    id: int
    vendor_id: int
    email: str
    member_role: str
    invite_token: str
    expires_at: datetime


# --------------------------------------------------------------------- Routes: POST /api/v1/vendors/me/change-requests [CREATE]
class VendorChangeRequestCreate(StrictRequestModel):
    change_type: ChangeRequestType
    contact_name: str | None = None
    business_email: EmailStr | None = None
    phone: str | None = None
    address_line: str | None = None
    city: str | None = None
    bank_name: str | None = None
    bank_account_number: str | None = None
    bank_proof_document_id: int | None = None

    @field_validator("contact_name")
    @classmethod
    def val_contact(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "contact_name", 3, 100)

    @field_validator("business_email", mode="after")
    @classmethod
    def val_email(cls, v: EmailStr | None) -> str | None:
        return str(v).lower() if v is not None else None

    @field_validator("phone")
    @classmethod
    def val_phone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not PHONE_E164_RE.match(cleaned):
            raise ValueError("Phone must be in E.164 format (e.g. +15551234567).")
        return cleaned

    @field_validator("address_line")
    @classmethod
    def val_addr(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "address_line", 5, 200)

    @field_validator("city")
    @classmethod
    def val_city(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "city", 2, 100)

    @field_validator("bank_name")
    @classmethod
    def val_bank_name(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "bank_name", 3, 100)

    @field_validator("bank_account_number")
    @classmethod
    def val_bank_acc(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not BANK_ACCOUNT_RE.match(cleaned):
            raise ValueError("Bank account number must be 8 to 20 digits.")
        return cleaned


# ------------------------ Routes: POST /api/v1/vendors/change-requests/{request_id}/verify [ACTION]; POST /api/v1/vendors/change-requests/{request_id}/decide [ACTION]
class VendorChangeDecisionRequest(StrictRequestModel):
    approve: bool
    comment: str

    @field_validator("comment")
    @classmethod
    def val_comment(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "comment", 10, 1000)
        assert cleaned is not None
        return cleaned


# ------------------------ Routes: POST /api/v1/vendors/me/change-requests [CREATE]; GET /api/v1/vendors/change-requests [READ]; POST /api/v1/vendors/change-requests/{request_id}/verify [ACTION]; +1 more
class VendorChangeRequestOut(ORMResponseModel):
    id: int
    vendor_id: int
    requested_by: int
    change_type: str
    payload: dict[str, Any]
    previous_snapshot: dict[str, Any]
    status: str
    bank_proof_document_id: int | None = None
    verifier_id: int | None = None
    verifier_comment: str | None = None
    verified_at: datetime | None = None
    compliance_manager_id: int | None = None
    compliance_comment: str | None = None
    decided_at: datetime | None = None
    created_at: datetime


# ------------------------------------------------------------------ Routes: GET /api/v1/vendors/{vendor_id}/bank-details [READ]
class UnmaskedBankDetailsOut(BaseModel):
    vendor_id: int
    bank_name: str | None = None
    bank_account_number: str | None = None


# ------------------------ Routes (via VersionCompareOut): GET /api/v1/quotations/{quotation_id}/versions/compare [READ]; GET /api/v1/requirements/{requirement_id}/versions/compare [READ]; GET /api/v1/vendors/{vendor_id}/versions/compare [READ]
class VersionDiffItemOut(BaseModel):
    field: str
    old: Any = None
    new: Any = None


# ------------------------ Routes: GET /api/v1/quotations/{quotation_id}/versions/compare [READ]; GET /api/v1/requirements/{requirement_id}/versions/compare [READ]; GET /api/v1/vendors/{vendor_id}/versions/compare [READ]
class VersionCompareOut(BaseModel):
    entity_type: str
    entity_id: int
    from_version: int
    to_version: int
    differences: list[VersionDiffItemOut]
