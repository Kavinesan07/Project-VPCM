from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import ORMResponseModel, StrictRequestModel, strip_and_check_len


class ManualScoreItem(StrictRequestModel):
    criterion_id: int
    score: int = Field(..., ge=0, le=10)
    justification: str

    @field_validator("justification")
    @classmethod
    def validate_justification(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "justification", 10, 500)
        assert cleaned is not None
        return cleaned


class QuotationScoresUpdateRequest(StrictRequestModel):
    scores: list[ManualScoreItem] = Field(..., min_length=1)


class RecommendRequest(StrictRequestModel):
    quotation_id: int
    recommendation_reason: str | None = None

    @field_validator("recommendation_reason")
    @classmethod
    def validate_reason(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "recommendation_reason", 30, 1000)


class ApprovalDecisionRequest(StrictRequestModel):
    comment: str

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "comment", 10, 1000)
        assert cleaned is not None
        return cleaned


class PurchaseOrderCreateRequest(StrictRequestModel):
    notes: str | None = None

    @field_validator("notes")
    @classmethod
    def validate_notes(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "notes", 1, 1000)


class PurchaseApprovalOut(ORMResponseModel):
    id: int
    purchase_id: int
    approver_id: int
    approver_name: str | None = None
    decision: str
    comment: str
    created_at: datetime


class PurchaseOut(ORMResponseModel):
    id: int
    requirement_id: int
    requirement_title: str | None = None
    quotation_id: int
    vendor_id: int | None = None
    vendor_name: str | None = None
    recommended_by: int
    recommendation_reason: str | None = None
    amount: Decimal
    currency: str
    required_approvals: int
    approvals_received: int = 0
    status: str
    decided_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    approvals: list[PurchaseApprovalOut] = Field(default_factory=list)
    purchase_order_id: int | None = None


class PaginatedPurchasesOut(BaseModel):
    items: list[PurchaseOut]
    total: int
    page: int
    page_size: int


class PurchaseOrderOut(ORMResponseModel):
    id: int
    po_number: str
    purchase_id: int
    requirement_id: int
    requirement_title: str | None = None
    vendor_id: int
    vendor_name: str | None = None
    unit_price: Decimal
    quantity: int
    total_amount: Decimal
    currency: str
    delivery_location: str
    delivery_target: date
    notes: str | None = None
    issued_by: int
    issued_at: datetime


class PaginatedPurchaseOrdersOut(BaseModel):
    items: list[PurchaseOrderOut]
    total: int
    page: int
    page_size: int
