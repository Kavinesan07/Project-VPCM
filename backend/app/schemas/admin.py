from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.dbmodel.enums import UserRole
from app.schemas.auth import UserOut
from app.schemas.common import ORMResponseModel, StrictRequestModel, strip_and_check_len


# ------------------------------------------------------------------------------------ Routes: POST /api/v1/admin/users [CREATE]
class AdminUserCreateRequest(StrictRequestModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72)
    full_name: str
    role: UserRole
    roles: list[UserRole] | None = None
    is_active: bool = True
    must_change_password: bool = False
    approval_limit: Decimal | None = None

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

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "full_name", 2, 150)
        assert cleaned is not None
        return cleaned

    @field_validator("role")
    @classmethod
    def reject_vendor_role(cls, v: UserRole) -> UserRole:
        if v == UserRole.VENDOR:
            raise ValueError("Vendors must register through /auth/register-vendor.")
        return v

    @field_validator("approval_limit")
    @classmethod
    def validate_limit(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v <= Decimal(0):
            raise ValueError("approval_limit must be > 0.")
        return v

    @model_validator(mode="after")
    def check_approver_limit(self) -> AdminUserCreateRequest:
        all_roles = set(self.roles or [self.role])
        if (
            UserRole.APPROVER in all_roles or UserRole.SENIOR_FINANCE_APPROVER in all_roles
        ) and self.approval_limit is None:
            raise ValueError("Approvers must have an approval_limit.")
        return self


# ------------------------------------------------------------------------- Routes: PATCH /api/v1/admin/users/{user_id} [UPDATE]
class AdminUserPatchRequest(StrictRequestModel):
    full_name: str | None = None
    role: UserRole | None = None
    is_active: bool | None = None
    must_change_password: bool | None = None
    approval_limit: Decimal | None = None
    roles: list[UserRole] | None = None

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "full_name", 2, 150)

    @field_validator("approval_limit")
    @classmethod
    def validate_limit(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v <= Decimal(0):
            raise ValueError("approval_limit must be > 0.")
        return v

    @model_validator(mode="after")
    def require_one_field(self) -> AdminUserPatchRequest:
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        return self


# --------------------------------------------------------------------------------------- Routes: GET /api/v1/admin/users [READ]
class PaginatedUsersOut(BaseModel):
    items: list[UserOut]
    total: int
    page: int
    page_size: int


# ---------------------------------------------------------------------- Routes: PATCH /api/v1/categories/{category_id} [UPDATE]
class CategoryPatchRequest(StrictRequestModel):
    is_active: bool | None = None
    over_delivery_tolerance_pct: Decimal | None = None

    @field_validator("over_delivery_tolerance_pct")
    @classmethod
    def validate_tolerance(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and (v < Decimal(0) or v > Decimal(5)):
            raise ValueError("over_delivery_tolerance_pct must be between 0 and 5.")
        return v


# ----------------------------------------- Routes (via ApprovalPolicyUpdateRequest): PUT /api/v1/admin/approval-policy [UPDATE]
class ApprovalBandSchema(StrictRequestModel):
    max_amount: Decimal | None = None
    required_approvals: int = Field(..., ge=1, le=5)
    requires_senior_finance: bool = False


# --------------------------------------------------------------------------- Routes: PUT /api/v1/admin/approval-policy [UPDATE]
class ApprovalPolicyUpdateRequest(StrictRequestModel):
    bands: list[ApprovalBandSchema] = Field(..., min_length=1, max_length=10)


# --------------------------------- Routes: GET /api/v1/admin/approval-policy [READ]; PUT /api/v1/admin/approval-policy [UPDATE]
class ApprovalPolicyOut(ORMResponseModel):
    id: int
    version: int
    bands: list[dict[str, Any]]
    updated_by: int | None = None
    created_at: datetime


# ------------------------------------------------------------ Routes (via PaginatedAuditLogsOut): GET /api/v1/audit-logs [READ]
class AuditLogOut(ORMResponseModel):
    id: int
    actor_id: int | None = None
    actor_email: str | None = None
    action: str
    entity_type: str
    entity_id: str | None = None
    details: dict[str, Any] | None = None
    request_id: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    created_at: datetime


# ---------------------------------------------------------------------------------------- Routes: GET /api/v1/audit-logs [READ]
class PaginatedAuditLogsOut(BaseModel):
    items: list[AuditLogOut]
    total: int
    page: int
    page_size: int


# ----------------------------------------------------------------------------------------- Routes: GET /api/v1/dashboard [READ]
class DashboardOut(BaseModel):
    role: str
    counts: dict[str, int | str]
