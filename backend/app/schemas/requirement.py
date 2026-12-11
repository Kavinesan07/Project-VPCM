from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from app.dbmodel.enums import CriterionType, UnitOfMeasure
from app.schemas.common import (
    ORMResponseModel,
    StrictRequestModel,
    strip_and_check_len,
    to_utc,
    validate_money,
)


class CategoryCreateRequest(StrictRequestModel):
    name: str
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "name", 2, 100)
        assert cleaned is not None
        return cleaned


class CategoryOut(ORMResponseModel):
    id: int
    name: str
    is_active: bool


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


class CriterionOut(ORMResponseModel):
    id: int
    name: str
    weight: int
    criterion_type: str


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


class RequirementPatchRequest(StrictRequestModel):
    version: int = Field(..., ge=1)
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


class RequirementCancelRequest(StrictRequestModel):
    reason: str

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "reason", 10, 500)
        assert cleaned is not None
        return cleaned


class InvitationCreateRequest(StrictRequestModel):
    vendor_id: int


class InvitationOut(ORMResponseModel):
    id: int
    requirement_id: int
    vendor_id: int
    vendor_name: str | None = None
    invited_by: int
    created_at: datetime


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


class PaginatedRequirementsOut(BaseModel):
    items: list[RequirementListItemOut]
    total: int
    page: int
    page_size: int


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
    invitations: list[InvitationOut] = Field(default_factory=list)
