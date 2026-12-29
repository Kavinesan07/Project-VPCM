from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.dbmodel.enums import CriterionType, UnitOfMeasure
from app.schemas.common import (
    ORMResponseModel,
    StrictRequestModel,
    strip_and_check_len,
    to_utc,
    validate_money,
)


# ------------------------------------------------------------------------------------- Routes: POST /api/v1/categories [CREATE]
class CategoryCreateRequest(StrictRequestModel):
    name: str
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "name", 2, 100)
        assert cleaned is not None
        return cleaned


# ------------------------ Routes: PATCH /api/v1/categories/{category_id} [UPDATE]; GET /api/v1/categories [READ]; POST /api/v1/categories [CREATE]
class CategoryOut(ORMResponseModel):
    id: int
    name: str
    is_active: bool
    over_delivery_tolerance_pct: Decimal = Decimal("0.00")


# ------------------------ Routes (via _validate_criteria_list, RequirementCreateRequest): POST /api/v1/requirements [CREATE]; PATCH /api/v1/requirements/{requirement_id} [UPDATE]
class CriterionInput(StrictRequestModel):
    name: str
    weight: int = Field(..., ge=1, le=100)
    criterion_type: CriterionType

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "name", 3, 100)
        assert cleaned is not None
        return cleaned


# ------------------------ Routes (via RequirementDetailOut): POST /api/v1/requirements/{requirement_id}/close-quotations [ACTION]; POST /api/v1/requirements [CREATE]; GET /api/v1/requirements/{requirement_id} [READ]; +3 more
class CriterionOut(ORMResponseModel):
    id: int
    name: str
    weight: int
    criterion_type: str


# ------------------------------------------------------------ Routes: POST /api/v1/requirements/{requirement_id}/items [CREATE]
class RequirementItemInput(StrictRequestModel):
    description: str
    quantity: int = Field(..., ge=1, le=100000)
    unit_of_measure: UnitOfMeasure
    estimated_unit_price: Decimal

    @field_validator("description")
    @classmethod
    def validate_desc(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "description", 5, 300)
        assert cleaned is not None
        return cleaned

    @field_validator("estimated_unit_price")
    @classmethod
    def validate_price(cls, v: Decimal) -> Decimal:
        checked = validate_money(v, "estimated_unit_price")
        assert checked is not None
        return checked


# ------------------------------------------------- Routes: PATCH /api/v1/requirements/{requirement_id}/items/{item_id} [UPDATE]
class RequirementItemPatchRequest(StrictRequestModel):
    version: int | None = Field(default=None, ge=1)
    change_reason: str | None = None
    description: str | None = None
    quantity: int | None = Field(default=None, ge=1, le=100000)
    unit_of_measure: UnitOfMeasure | None = None
    estimated_unit_price: Decimal | None = None

    @field_validator("change_reason")
    @classmethod
    def validate_reason(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "change_reason", 3, 200)

    @field_validator("description")
    @classmethod
    def validate_desc(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "description", 5, 300)

    @field_validator("estimated_unit_price")
    @classmethod
    def validate_price(cls, v: Decimal | None) -> Decimal | None:
        return validate_money(v, "estimated_unit_price")

    @model_validator(mode="after")
    def require_field(self) -> RequirementItemPatchRequest:
        editable = self.model_fields_set - {"version", "change_reason"}
        if not editable:
            raise ValueError("At least one item field must be provided.")
        return self


# ------------------------ Routes: GET /api/v1/requirements/{requirement_id}/items [READ]; POST /api/v1/requirements/{requirement_id}/items [CREATE]; PATCH /api/v1/requirements/{requirement_id}/items/{item_id} [UPDATE]
class RequirementItemOut(ORMResponseModel):
    id: int
    requirement_id: int
    line_number: int
    description: str
    quantity: int
    unit_of_measure: str
    estimated_unit_price: Decimal
    estimated_total: Decimal
    created_at: datetime


# ------------------------------------------------------------ Routes: GET /api/v1/requirements/{requirement_id}/versions [READ]
class RequirementVersionOut(ORMResponseModel):
    id: int
    requirement_id: int
    version_number: int
    snapshot: dict[str, Any]
    change_reason: str | None = None
    changed_by: int
    created_at: datetime


# ------------------------ Schema Validator (_validate_criteria_list) | Used by: requirement.py:RequirementCreateRequest, requirement.py:RequirementPatchRequest
def _validate_criteria_list(
    criteria: list[CriterionInput] | None,
) -> list[CriterionInput] | None:
    if criteria is None:
        return None
    if len(criteria) < 2 or len(criteria) > 5:
        raise ValueError("Requirements must have between 2 and 5 evaluation criteria.")
    if sum(c.weight for c in criteria) != 100:
        raise ValueError("Criteria weights must sum to exactly 100.")
    price_count = sum(1 for c in criteria if c.criterion_type == CriterionType.PRICE)
    if price_count != 1:
        raise ValueError("Exactly one criterion must have type PRICE.")
    names = [c.name.lower() for c in criteria]
    if len(set(names)) != len(names):
        raise ValueError("Criterion names must be unique.")
    return criteria


# ----------------------------------------------------------------------------------- Routes: POST /api/v1/requirements [CREATE]
class RequirementCreateRequest(StrictRequestModel):
    title: str
    category_id: int
    description: str | None = None
    quantity: int | None = Field(default=None, ge=1, le=100000)
    unit_of_measure: UnitOfMeasure | None = None
    estimated_unit_price: Decimal | None = None
    specifications: str | None = None
    delivery_location: str | None = None
    quotation_deadline: datetime | None = None
    delivery_target: date | None = None
    criteria: list[CriterionInput] | None = None
    items: list[RequirementItemInput] | None = Field(default=None, min_length=1, max_length=20)

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "title", 10, 150)
        assert cleaned is not None
        return cleaned

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "description", 30, 2000)

    @field_validator("estimated_unit_price")
    @classmethod
    def validate_est_price(cls, v: Decimal | None) -> Decimal | None:
        return validate_money(v, "estimated_unit_price")

    @field_validator("specifications")
    @classmethod
    def validate_specs(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "specifications", 20, 3000)

    @field_validator("delivery_location")
    @classmethod
    def validate_location(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "delivery_location", 5, 200)

    @field_validator("quotation_deadline")
    @classmethod
    def normalize_deadline(cls, v: datetime | None) -> datetime | None:
        return to_utc(v)

    @field_validator("criteria")
    @classmethod
    def check_criteria(cls, v: list[CriterionInput] | None) -> list[CriterionInput] | None:
        return _validate_criteria_list(v)


# ----------------------------------------------------------------- Routes: PATCH /api/v1/requirements/{requirement_id} [UPDATE]
class RequirementPatchRequest(StrictRequestModel):
    version: int = Field(..., ge=1)
    change_reason: str | None = None
    title: str | None = None
    category_id: int | None = None
    description: str | None = None
    quantity: int | None = Field(default=None, ge=1, le=100000)
    unit_of_measure: UnitOfMeasure | None = None
    estimated_unit_price: Decimal | None = None
    specifications: str | None = None
    delivery_location: str | None = None
    quotation_deadline: datetime | None = None
    delivery_target: date | None = None
    criteria: list[CriterionInput] | None = None
    items: list[RequirementItemInput] | None = Field(default=None, min_length=1, max_length=20)

    @field_validator("change_reason")
    @classmethod
    def validate_change_reason(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "change_reason", 3, 200)

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "title", 10, 150)

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "description", 30, 2000)

    @field_validator("estimated_unit_price")
    @classmethod
    def validate_est_price(cls, v: Decimal | None) -> Decimal | None:
        return validate_money(v, "estimated_unit_price")

    @field_validator("specifications")
    @classmethod
    def validate_specs(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "specifications", 20, 3000)

    @field_validator("delivery_location")
    @classmethod
    def validate_location(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "delivery_location", 5, 200)

    @field_validator("quotation_deadline")
    @classmethod
    def normalize_deadline(cls, v: datetime | None) -> datetime | None:
        return to_utc(v)

    @field_validator("criteria")
    @classmethod
    def check_criteria(cls, v: list[CriterionInput] | None) -> list[CriterionInput] | None:
        return _validate_criteria_list(v)


# ----------------------------------------------------------- Routes: POST /api/v1/requirements/{requirement_id}/cancel [ACTION]
class RequirementCancelRequest(StrictRequestModel):
    reason: str

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "reason", 10, 500)
        assert cleaned is not None
        return cleaned


# ------------------------------------------------------ Routes: POST /api/v1/requirements/{requirement_id}/invitations [CREATE]
class InvitationCreateRequest(StrictRequestModel):
    vendor_id: int


# ------------------------------------------------------ Routes: POST /api/v1/requirements/{requirement_id}/invitations [CREATE]
class InvitationOut(ORMResponseModel):
    id: int
    requirement_id: int
    vendor_id: int
    vendor_name: str | None = None
    invited_by: int
    created_at: datetime


# ------------------------------------------------------- Routes (via PaginatedRequirementsOut): GET /api/v1/requirements [READ]
class RequirementListItemOut(ORMResponseModel):
    id: int
    title: str
    category_id: int
    category_name: str | None = None
    created_by: int
    quantity: int | None = None
    unit_of_measure: str | None = None
    estimated_total: Decimal | None = None
    currency: str
    quotation_deadline: datetime | None = None
    delivery_target: date | None = None
    status: str
    version: int
    created_at: datetime


# -------------------------------------------------------------------------------------- Routes: GET /api/v1/requirements [READ]
class PaginatedRequirementsOut(BaseModel):
    items: list[RequirementListItemOut]
    total: int
    page: int
    page_size: int


# ------------------------ Routes: POST /api/v1/requirements/{requirement_id}/close-quotations [ACTION]; POST /api/v1/requirements [CREATE]; GET /api/v1/requirements/{requirement_id} [READ]; +3 more
class RequirementDetailOut(ORMResponseModel):
    id: int
    title: str
    description: str | None = None
    category_id: int
    category_name: str | None = None
    created_by: int
    quantity: int | None = None
    unit_of_measure: str | None = None
    estimated_unit_price: Decimal | None = None
    estimated_total: Decimal | None = None
    currency: str
    specifications: str | None = None
    delivery_location: str | None = None
    quotation_deadline: datetime | None = None
    delivery_target: date | None = None
    status: str
    cancel_reason: str | None = None
    version: int
    published_at: datetime | None = None
    closed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    criteria: list[CriterionOut] = Field(default_factory=list)
    items: list[RequirementItemOut] = Field(default_factory=list)
    invitations: list[InvitationOut] = Field(default_factory=list)
