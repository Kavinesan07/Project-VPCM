from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import (
    ORMResponseModel,
    StrictRequestModel,
    strip_and_check_len,
    validate_money,
)
from app.schemas.requirement import RequirementItemOut


# --------------------------------------------------------------------------------------- Routes: GET /api/v1/invitations [READ]
class VendorInvitationOut(BaseModel):
    invitation_id: int
    requirement_id: int
    requirement_title: str
    requirement_status: str
    category_name: str | None = None
    description: str | None = None
    specifications: str | None = None
    quantity: int | None = None
    unit_of_measure: str | None = None
    estimated_unit_price: Decimal | None = None
    estimated_total: Decimal | None = None
    currency: str
    delivery_location: str | None = None
    quotation_deadline: datetime | None = None
    delivery_target: date | None = None
    items: list[RequirementItemOut] = Field(default_factory=list)
    quotation_id: int | None = None
    quotation_status: str | None = None


# ------------------------ Routes (via QuotationItemsReplaceRequest, QuotationCreateRequest): PUT /api/v1/quotations/{quotation_id}/items [UPDATE]; POST /api/v1/invitations/{invitation_id}/quotation [CREATE]; PATCH /api/v1/quotations/{quotation_id} [UPDATE]
class QuotationItemInput(StrictRequestModel):
    requirement_item_id: int
    unit_price: Decimal
    quantity: int = Field(..., ge=1, le=100000)

    @field_validator("unit_price")
    @classmethod
    def validate_unit_price(cls, v: Decimal) -> Decimal:
        checked = validate_money(v, "unit_price")
        assert checked is not None
        return checked


# ----------------------------------------------------------------- Routes: PUT /api/v1/quotations/{quotation_id}/items [UPDATE]
class QuotationItemsReplaceRequest(StrictRequestModel):
    items: list[QuotationItemInput] = Field(..., min_length=1, max_length=20)
    change_reason: str | None = None

    @field_validator("change_reason")
    @classmethod
    def validate_reason(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "change_reason", 3, 200)


# ----------------------------------------------------- Routes: PATCH /api/v1/quotations/{quotation_id}/items/{item_id} [UPDATE]
class QuotationItemPatchRequest(StrictRequestModel):
    unit_price: Decimal | None = None
    quantity: int | None = Field(default=None, ge=1, le=100000)
    change_reason: str | None = None

    @field_validator("unit_price")
    @classmethod
    def validate_unit_price(cls, v: Decimal | None) -> Decimal | None:
        return validate_money(v, "unit_price")

    @field_validator("change_reason")
    @classmethod
    def validate_reason(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "change_reason", 3, 200)

    @model_validator(mode="after")
    def require_field(self) -> QuotationItemPatchRequest:
        editable = self.model_fields_set - {"change_reason"}
        if not editable:
            raise ValueError("Provide unit_price or quantity.")
        return self


# ------------------------ Routes: GET /api/v1/quotations/{quotation_id}/items [READ]; PUT /api/v1/quotations/{quotation_id}/items [UPDATE]; PATCH /api/v1/quotations/{quotation_id}/items/{item_id} [UPDATE]
class QuotationItemOut(ORMResponseModel):
    id: int
    quotation_id: int
    requirement_item_id: int
    description: str | None = None
    unit_of_measure: str | None = None
    unit_price: Decimal
    quantity: int
    line_total: Decimal


# --------------------------------------------------------------- Routes: POST /api/v1/quotations/{quotation_id}/revise [CREATE]
class QuotationReviseRequest(StrictRequestModel):
    change_reason: str | None = None

    @field_validator("change_reason")
    @classmethod
    def validate_reason(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "change_reason", 3, 200)


# ---------------------------------------------------------------- Routes: GET /api/v1/quotations/{quotation_id}/versions [READ]
class QuotationVersionOut(ORMResponseModel):
    id: int
    quotation_id: int
    version_number: int
    snapshot: dict[str, Any]
    change_reason: str | None = None
    changed_by: int
    created_at: datetime


# ---------------------------------------------------------- Routes: POST /api/v1/invitations/{invitation_id}/quotation [CREATE]
class QuotationCreateRequest(StrictRequestModel):
    unit_price: Decimal | None = None
    quantity: int | None = Field(default=None, ge=1, le=100000)
    items: list[QuotationItemInput] | None = Field(default=None, min_length=1, max_length=20)
    lead_time_days: int = Field(..., ge=1, le=365)
    valid_until: date
    technical_response: str

    @field_validator("unit_price")
    @classmethod
    def validate_unit_price(cls, v: Decimal | None) -> Decimal | None:
        return validate_money(v, "unit_price")

    @field_validator("technical_response")
    @classmethod
    def validate_tech(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "technical_response", 30, 3000)
        assert cleaned is not None
        return cleaned

    @model_validator(mode="after")
    def require_pricing(self) -> QuotationCreateRequest:
        if self.items is None and (self.unit_price is None or self.quantity is None):
            raise ValueError("Provide either line items or unit_price and quantity.")
        return self


# --------------------------------------------------------------------- Routes: PATCH /api/v1/quotations/{quotation_id} [UPDATE]
class QuotationPatchRequest(StrictRequestModel):
    unit_price: Decimal | None = None
    quantity: int | None = Field(default=None, ge=1, le=100000)
    items: list[QuotationItemInput] | None = Field(default=None, min_length=1, max_length=20)
    change_reason: str | None = None
    lead_time_days: int | None = Field(default=None, ge=1, le=365)
    valid_until: date | None = None
    technical_response: str | None = None

    @field_validator("unit_price")
    @classmethod
    def validate_unit_price(cls, v: Decimal | None) -> Decimal | None:
        return validate_money(v, "unit_price")

    @field_validator("change_reason")
    @classmethod
    def validate_reason(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "change_reason", 3, 200)

    @field_validator("technical_response")
    @classmethod
    def validate_tech(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "technical_response", 30, 3000)

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> QuotationPatchRequest:
        editable = self.model_fields_set - {"change_reason"}
        if not editable:
            raise ValueError("At least one field must be provided.")
        return self


# ------------------------ Routes (via QuotationOut): PUT /api/v1/requirements/{requirement_id}/quotations/{quotation_id}/scores [UPDATE]; POST /api/v1/invitations/{invitation_id}/quotation [CREATE]; GET /api/v1/quotations/{quotation_id} [READ]; +4 more
class QuotationScoreOut(ORMResponseModel):
    id: int
    criterion_id: int
    criterion_name: str | None = None
    weight: int | None = None
    score: int
    justification: str
    scored_by: int
    updated_at: datetime


# ------------------------ Routes: PUT /api/v1/requirements/{requirement_id}/quotations/{quotation_id}/scores [UPDATE]; POST /api/v1/invitations/{invitation_id}/quotation [CREATE]; GET /api/v1/quotations/{quotation_id} [READ]; +4 more
class QuotationOut(ORMResponseModel):
    id: int
    invitation_id: int
    requirement_id: int
    vendor_id: int
    vendor_name: str | None = None
    unit_price: Decimal
    quantity: int
    total_price: Decimal
    lead_time_days: int
    valid_until: date
    technical_response: str
    supporting_original_filename: str | None = None
    revision_number: int = 1
    parent_quotation_id: int | None = None
    status: str
    price_score: Decimal | None = None
    weighted_total: Decimal | None = None
    items: list[QuotationItemOut] = Field(default_factory=list)
    scores: list[QuotationScoreOut] = Field(default_factory=list)
    submitted_at: datetime | None = None
    superseded_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


# ------------------------ Routes (via RequirementQuotationsResponse): GET /api/v1/requirements/{requirement_id}/quotations [READ]
class SealedSubmissionStatusOut(BaseModel):
    invitation_id: int
    vendor_id: int
    vendor_name: str
    submitted: bool
    submitted_at: datetime | None = None


# ---------------------------------------------------------- Routes: GET /api/v1/requirements/{requirement_id}/quotations [READ]
class RequirementQuotationsResponse(BaseModel):
    sealed: bool
    submissions: list[SealedSubmissionStatusOut] = Field(default_factory=list)
    quotations: list[QuotationOut] = Field(default_factory=list)
