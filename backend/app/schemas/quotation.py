from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import (
    ORMResponseModel,
    StrictRequestModel,
    strip_and_check_len,
    validate_money,
)


class VendorInvitationOut(BaseModel):
    invitation_id: int
    requirement_id: int
    requirement_title: str
    requirement_status: str
    quantity: int | None = None
    unit_of_measure: str | None = None
    currency: str
    delivery_location: str | None = None
    quotation_deadline: datetime | None = None
    delivery_target: date | None = None
    quotation_id: int | None = None
    quotation_status: str | None = None


class QuotationCreateRequest(StrictRequestModel):
    unit_price: Decimal
    quantity: int = Field(..., ge=1, le=100000)
    lead_time_days: int = Field(..., ge=1, le=365)
    valid_until: date
    technical_response: str

    @field_validator("unit_price")
    @classmethod
    def validate_unit_price(cls, v: Decimal) -> Decimal:
        checked = validate_money(v, "unit_price")
        assert checked is not None
        return checked

    @field_validator("technical_response")
    @classmethod
    def validate_tech(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "technical_response", 30, 3000)
        assert cleaned is not None
        return cleaned


class QuotationPatchRequest(StrictRequestModel):
    unit_price: Decimal | None = None
    quantity: int | None = Field(default=None, ge=1, le=100000)
    lead_time_days: int | None = Field(default=None, ge=1, le=365)
    valid_until: date | None = None
    technical_response: str | None = None

    @field_validator("unit_price")
    @classmethod
    def validate_unit_price(cls, v: Decimal | None) -> Decimal | None:
        return validate_money(v, "unit_price")

    @field_validator("technical_response")
    @classmethod
    def validate_tech(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "technical_response", 30, 3000)

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "QuotationPatchRequest":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        return self


class QuotationScoreOut(ORMResponseModel):
    id: int
    criterion_id: int
    criterion_name: str | None = None
    weight: int | None = None
    score: int
    justification: str
    scored_by: int
    updated_at: datetime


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
    status: str
    price_score: Decimal | None = None
    weighted_total: Decimal | None = None
    scores: list[QuotationScoreOut] = Field(default_factory=list)
    submitted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class SealedSubmissionStatusOut(BaseModel):
    invitation_id: int
    vendor_id: int
    vendor_name: str
    submitted: bool
    submitted_at: datetime | None = None


class RequirementQuotationsResponse(BaseModel):
    sealed: bool
    submissions: list[SealedSubmissionStatusOut] = Field(default_factory=list)
    quotations: list[QuotationOut] = Field(default_factory=list)
