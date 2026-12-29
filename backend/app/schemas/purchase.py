from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.dbmodel.enums import DiscrepancyResolution, DiscrepancyType
from app.schemas.common import ORMResponseModel, StrictRequestModel, strip_and_check_len


# ------------------------ Routes (via QuotationScoresUpdateRequest): PUT /api/v1/requirements/{requirement_id}/quotations/{quotation_id}/scores [UPDATE]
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


# ---------------------------------- Routes: PUT /api/v1/requirements/{requirement_id}/quotations/{quotation_id}/scores [UPDATE]
class QuotationScoresUpdateRequest(StrictRequestModel):
    scores: list[ManualScoreItem] = Field(..., min_length=1)


# ----------------------------------------------- Routes: GET /api/v1/evaluators [READ]
class EvaluatorOptionOut(ORMResponseModel):
    id: int
    full_name: str | None = None
    email: str


# ----------------------------------------------- Routes: PUT /api/v1/requirements/{requirement_id}/evaluators [UPDATE]
class AssignEvaluatorsRequest(StrictRequestModel):
    evaluator_ids: list[int] = Field(..., min_length=0, max_length=5)

    @field_validator("evaluator_ids")
    @classmethod
    def validate_unique(cls, v: list[int]) -> list[int]:
        if len(set(v)) != len(v):
            raise ValueError("evaluator_ids must not contain duplicates.")
        return v


# ----------------------------------------------- Routes: POST /api/v1/requirements/{requirement_id}/evaluators [CREATE]
class AddEvaluatorRequest(StrictRequestModel):
    evaluator_id: int


# ------------------------ Routes: GET/PUT/POST /api/v1/requirements/{requirement_id}/evaluators [READ/UPDATE/CREATE]
class EvaluatorAssignmentOut(ORMResponseModel):
    id: int
    requirement_id: int
    evaluator_id: int
    evaluator_name: str | None = None
    evaluator_email: str | None = None
    has_declared: bool = False
    has_conflict: bool | None = None
    conflicted_vendor_ids: list[int] = Field(default_factory=list)
    submitted: bool = False
    submitted_at: datetime | None = None
    created_at: datetime


# ---------------------------------- Routes: POST /api/v1/requirements/{requirement_id}/conflict-declarations [CREATE]
class ConflictDeclarationRequest(StrictRequestModel):
    has_conflict: bool = False
    conflicted_vendor_ids: list[int] = Field(default_factory=list)
    statement_confirmed: bool
    notes: str | None = None

    @field_validator("notes")
    @classmethod
    def validate_notes(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "notes", 1, 500)

    @model_validator(mode="after")
    def validate_conflict_fields(self) -> ConflictDeclarationRequest:
        if not self.statement_confirmed:
            raise ValueError(
                'You must confirm the statement "I have no other conflict of interest".'
            )
        unique_ids = list(dict.fromkeys(self.conflicted_vendor_ids))
        self.conflicted_vendor_ids = unique_ids
        if self.has_conflict and not unique_ids:
            raise ValueError("Select at least one conflicted vendor when has_conflict is true.")
        if not self.has_conflict and unique_ids:
            raise ValueError("conflicted_vendor_ids must be empty when has_conflict is false.")
        return self


# ------------------------- Routes: GET/POST /api/v1/requirements/{requirement_id}/conflict-declarations [READ/CREATE]
class ConflictDeclarationOut(ORMResponseModel):
    id: int
    requirement_id: int
    evaluator_id: int
    evaluator_name: str | None = None
    has_conflict: bool
    conflicted_vendor_ids: list[int] = Field(default_factory=list)
    statement_confirmed: bool
    notes: str | None = None
    created_at: datetime


# ------------------------------- Routes: POST /api/v1/requirements/{requirement_id}/evaluations/submit [ACTION]
class EvaluationSubmissionOut(ORMResponseModel):
    id: int
    requirement_id: int
    evaluator_id: int
    submitted_at: datetime


# ------------------------------- Routes (via EvaluationSummaryOut): GET /api/v1/requirements/{requirement_id}/evaluations/summary [READ]
class EvaluationRankingOut(BaseModel):
    rank: int
    quotation_id: int
    vendor_id: int
    vendor_name: str | None = None
    total_price: Decimal
    price_score: Decimal | None = None
    weighted_total: Decimal | None = None
    submitted_at: datetime | None = None
    non_conflicted_evaluator_count: int = 0
    scored_evaluator_count: int = 0
    tied_with_next: bool = False


# ------------------------------- Routes: GET /api/v1/requirements/{requirement_id}/evaluations/summary [READ]
class EvaluationSummaryOut(BaseModel):
    requirement_id: int
    panel_assigned: bool
    evaluators: list[EvaluatorAssignmentOut] = Field(default_factory=list)
    declarations: list[ConflictDeclarationOut] = Field(default_factory=list)
    all_submitted: bool = False
    ready_to_recommend: bool = False
    warnings: list[str] = Field(default_factory=list)
    rankings: list[EvaluationRankingOut] = Field(default_factory=list)


# -------------------------------------------------------- Routes: POST /api/v1/requirements/{requirement_id}/recommend [CREATE]
class RecommendRequest(StrictRequestModel):
    quotation_id: int
    recommendation_reason: str | None = None
    new_round: bool = False

    @field_validator("recommendation_reason")
    @classmethod
    def validate_reason(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "recommendation_reason", 30, 1000)


# ------------------------ Routes: POST /api/v1/purchases/{purchase_id}/approve [ACTION]; POST /api/v1/purchases/{purchase_id}/reject [ACTION]
class ApprovalDecisionRequest(StrictRequestModel):
    comment: str

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "comment", 10, 1000)
        assert cleaned is not None
        return cleaned


# --------------------------------------------------------- Routes: POST /api/v1/purchases/{purchase_id}/purchase-order [CREATE]
class PurchaseOrderCreateRequest(StrictRequestModel):
    notes: str | None = None
    receiving_officer_id: int | None = None

    @field_validator("notes")
    @classmethod
    def validate_notes(cls, v: str | None) -> str | None:
        return strip_and_check_len(v, "notes", 1, 1000)


# --------------------------------------------- Routes: GET /api/v1/receiving-officers [READ]
class ReceivingOfficerOut(ORMResponseModel):
    id: int
    full_name: str
    email: str


# --------------------------------------------- Routes: PATCH /api/v1/purchase-orders/{po_id}/receiving-officer [UPDATE]
class PurchaseOrderAssignReceiverRequest(StrictRequestModel):
    receiving_officer_id: int


# --------------------------------------------------- Routes: POST /api/v1/purchase-orders/{po_id}/cancel [ACTION]
class PurchaseOrderCancelRequest(StrictRequestModel):
    reason: str

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "reason", 20, 1000)
        assert cleaned is not None
        return cleaned


# ------------------------ Routes (via PurchaseOut): POST /api/v1/requirements/{requirement_id}/recommend [CREATE]; POST /api/v1/purchases/{purchase_id}/approve [ACTION]; POST /api/v1/purchases/{purchase_id}/reject [ACTION]
class PurchaseApprovalOut(ORMResponseModel):
    id: int
    purchase_id: int
    approval_round: int = 1
    approver_id: int
    approver_name: str | None = None
    decision: str
    comment: str
    created_at: datetime


# ------------------------ Routes: POST /api/v1/requirements/{requirement_id}/recommend [CREATE]; POST /api/v1/purchases/{purchase_id}/approve [ACTION]; POST /api/v1/purchases/{purchase_id}/reject [ACTION]
class PurchaseOut(ORMResponseModel):
    id: int
    requirement_id: int
    requirement_title: str | None = None
    quotation_id: int
    vendor_id: int | None = None
    vendor_name: str | None = None
    vendor_status: str | None = None
    recommended_by: int
    recommendation_reason: str | None = None
    amount: Decimal
    currency: str
    required_approvals: int
    approval_policy_version: int = 1
    approval_round: int = 1
    requires_senior_finance: bool = False
    approvals_received: int = 0
    status: str
    decided_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    approvals: list[PurchaseApprovalOut] = Field(default_factory=list)
    purchase_order_id: int | None = None


# ----------------------------------------------------------------------------------------- Routes: GET /api/v1/purchases [READ]
class PaginatedPurchasesOut(BaseModel):
    items: list[PurchaseOut]
    total: int
    page: int
    page_size: int


# --------------------------------------------- Routes (via PurchaseOrderOut): GET/POST purchase-orders [READ/CREATE]
class PurchaseOrderItemOut(ORMResponseModel):
    id: int
    purchase_order_id: int
    requirement_item_id: int | None = None
    description: str
    unit_price: Decimal
    ordered_qty: int
    total_amount: Decimal
    accepted_qty: int = 0
    written_off_qty: int = 0
    outstanding_qty: int = 0
    over_delivery_tolerance_pct: Decimal = Decimal("0.00")
    max_allowed_qty: int = 0


# --------------------------------------------- Routes: POST /api/v1/purchase-orders/{po_id}/receipts [CREATE]
class POReceiptItemInput(StrictRequestModel):
    po_item_id: int
    received_qty: int = Field(..., ge=0)
    accepted_qty: int = Field(..., ge=0)
    rejected_qty: int = Field(..., ge=0)
    damaged_qty: int = Field(..., ge=0)

    @model_validator(mode="after")
    def validate_qty_balance(self) -> POReceiptItemInput:
        if self.accepted_qty + self.rejected_qty + self.damaged_qty != self.received_qty:
            raise ValueError(
                "accepted_qty + rejected_qty + damaged_qty must equal received_qty."
            )
        return self


# --------------------------------------------- Routes (via POReceiptOut): GET/POST /api/v1/purchase-orders/{po_id}/receipts [READ/CREATE]
class POReceiptItemOut(ORMResponseModel):
    id: int
    receipt_id: int
    po_item_id: int
    description: str | None = None
    received_qty: int
    accepted_qty: int
    rejected_qty: int
    damaged_qty: int


# --------------------------------------------- Routes: GET/POST /api/v1/purchase-orders/{po_id}/receipts [READ/CREATE]
class POReceiptOut(ORMResponseModel):
    id: int
    purchase_order_id: int
    received_by: int
    received_by_name: str | None = None
    received_on: date
    delivery_note_ref: str
    notes: str | None = None
    evidence_original_filename: str
    evidence_content_type: str
    evidence_file_size: int
    created_at: datetime
    items: list[POReceiptItemOut] = Field(default_factory=list)


# --------------------------------------------- Routes: POST /api/v1/purchase-orders/{po_id}/discrepancies [CREATE]
class PODiscrepancyCreateRequest(StrictRequestModel):
    receipt_id: int | None = None
    po_item_id: int | None = None
    discrepancy_type: DiscrepancyType
    description: str

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "description", 10, 1000)
        assert cleaned is not None
        return cleaned


# --------------------------------------------- Routes: POST /api/v1/purchase-orders/{po_id}/discrepancies/{discrepancy_id}/resolve [ACTION]
class PODiscrepancyResolveRequest(StrictRequestModel):
    resolution: DiscrepancyResolution
    resolution_comment: str
    credit_amount: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    written_off_qty: int = Field(default=0, ge=0)

    @field_validator("resolution_comment")
    @classmethod
    def validate_comment(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "resolution_comment", 10, 1000)
        assert cleaned is not None
        return cleaned

    @model_validator(mode="after")
    def validate_resolution_fields(self) -> PODiscrepancyResolveRequest:
        if self.resolution == DiscrepancyResolution.CREDIT_AGREED and self.credit_amount is None:
            raise ValueError("credit_amount is required for CREDIT_AGREED resolution.")
        if self.resolution == DiscrepancyResolution.WRITTEN_OFF and self.written_off_qty <= 0:
            raise ValueError("written_off_qty (> 0) is required for WRITTEN_OFF resolution.")
        return self


# --------------------------------------------- Routes (via PurchaseOrderOut): GET/POST/resolve discrepancies
class PODiscrepancyOut(ORMResponseModel):
    id: int
    purchase_order_id: int
    receipt_id: int | None = None
    po_item_id: int | None = None
    discrepancy_type: str
    description: str
    status: str
    resolution: str | None = None
    resolution_comment: str | None = None
    credit_amount: Decimal | None = None
    written_off_qty: int = 0
    raised_by: int
    resolved_by: int | None = None
    resolved_at: datetime | None = None
    created_at: datetime


# --------------------------------------------- Routes: POST /api/v1/purchase-orders/{po_id}/performance/rate [ACTION]
class VendorPerformanceRateRequest(StrictRequestModel):
    officer_rating: int = Field(..., ge=1, le=5)
    officer_comment: str

    @field_validator("officer_comment")
    @classmethod
    def validate_comment(cls, v: str) -> str:
        cleaned = strip_and_check_len(v, "officer_comment", 10, 500)
        assert cleaned is not None
        return cleaned


# --------------------------------------------- Routes (via PurchaseOrderOut): VendorPerformance record
class VendorPerformanceOut(ORMResponseModel):
    id: int
    purchase_order_id: int
    vendor_id: int
    on_time: bool
    quality_rate: Decimal
    discrepancy_count: int
    officer_rating: int | None = None
    officer_comment: str | None = None
    rated_by: int | None = None
    rated_at: datetime | None = None
    created_at: datetime


# --------------------------------------------- Routes: GET /api/v1/vendors/{vendor_id}/scorecard [READ]
class VendorScorecardOut(BaseModel):
    vendor_id: int
    orders_12m: int
    on_time_pct: Decimal | None = None
    avg_quality_pct: Decimal | None = None
    avg_rating: Decimal | None = None
    total_discrepancies_12m: int = 0
    recent_performances: list[VendorPerformanceOut] = Field(default_factory=list)


# ------------------------ Routes: POST /api/v1/purchases/{purchase_id}/purchase-order [CREATE]; GET /api/v1/purchase-orders/{po_id} [READ]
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
    status: str = "ISSUED"
    receiving_officer_id: int | None = None
    receiving_officer_name: str | None = None
    acknowledged_at: datetime | None = None
    acknowledgement_overdue: bool = False
    cancelled_at: datetime | None = None
    cancel_reason: str | None = None
    closed_at: datetime | None = None
    issued_by: int
    issued_at: datetime
    items: list[PurchaseOrderItemOut] = Field(default_factory=list)
    receipts: list[POReceiptOut] = Field(default_factory=list)
    discrepancies: list[PODiscrepancyOut] = Field(default_factory=list)
    performance: VendorPerformanceOut | None = None


# ----------------------------------------------------------------------------------- Routes: GET /api/v1/purchase-orders [READ]
class PaginatedPurchaseOrdersOut(BaseModel):
    items: list[PurchaseOrderOut]
    total: int
    page: int
    page_size: int
