import json
from datetime import date

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    Form,
    Query,
    Response,
    UploadFile,
    status,
)
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.permissions import require_roles
from app.database import get_db
from app.dbmodel.enums import PurchaseStatus, UserRole
from app.dbmodel.models import User
from app.schemas.purchase import (
    AddEvaluatorRequest,
    ApprovalDecisionRequest,
    AssignEvaluatorsRequest,
    ConflictDeclarationOut,
    ConflictDeclarationRequest,
    EvaluationSubmissionOut,
    EvaluationSummaryOut,
    EvaluatorAssignmentOut,
    EvaluatorOptionOut,
    PaginatedPurchaseOrdersOut,
    PaginatedPurchasesOut,
    PODiscrepancyCreateRequest,
    PODiscrepancyOut,
    PODiscrepancyResolveRequest,
    POReceiptItemInput,
    POReceiptOut,
    PurchaseOrderAssignReceiverRequest,
    PurchaseOrderCancelRequest,
    PurchaseOrderCreateRequest,
    PurchaseOrderOut,
    PurchaseOut,
    QuotationScoresUpdateRequest,
    ReceivingOfficerOut,
    RecommendRequest,
    VendorPerformanceOut,
    VendorPerformanceRateRequest,
)
from app.schemas.quotation import QuotationOut
from app.services import purchase_service, receiving_service

router = APIRouter(tags=["Evaluation, Approvals & Purchase Orders"])

_RECEIPT_ITEMS_ADAPTER = TypeAdapter(list[POReceiptItemInput])


# ------------------------ [READ] Route: GET /api/v1/evaluators | Service: purchase_service.list_available_evaluators | Schemas: EvaluatorOptionOut
@router.get("/evaluators", response_model=list[EvaluatorOptionOut])
def list_available_evaluators(
    _: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> list[EvaluatorOptionOut]:
    return purchase_service.list_available_evaluators(db)


# ------------------------ [READ] Route: GET /api/v1/requirements/{requirement_id}/evaluators | Service: purchase_service.list_evaluators
@router.get(
    "/requirements/{requirement_id}/evaluators",
    response_model=list[EvaluatorAssignmentOut],
)
def list_evaluators(
    requirement_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.PROCUREMENT_OFFICER,
            UserRole.EVALUATOR,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> list[EvaluatorAssignmentOut]:
    return purchase_service.list_evaluators(db, current_user, requirement_id)


# ------------------------ [UPDATE] Route: PUT /api/v1/requirements/{requirement_id}/evaluators | Service: purchase_service.assign_evaluators
@router.put(
    "/requirements/{requirement_id}/evaluators",
    response_model=list[EvaluatorAssignmentOut],
)
def assign_evaluators(
    requirement_id: int,
    payload: AssignEvaluatorsRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> list[EvaluatorAssignmentOut]:
    return purchase_service.assign_evaluators(db, current_user, requirement_id, payload)


# ------------------------ [CREATE] Route: POST /api/v1/requirements/{requirement_id}/evaluators | Service: purchase_service.add_evaluator
@router.post(
    "/requirements/{requirement_id}/evaluators",
    response_model=EvaluatorAssignmentOut,
    status_code=status.HTTP_201_CREATED,
)
def add_evaluator(
    requirement_id: int,
    payload: AddEvaluatorRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> EvaluatorAssignmentOut:
    return purchase_service.add_evaluator(db, current_user, requirement_id, payload)


# ------------------------ [READ] Route: GET /api/v1/requirements/{requirement_id}/conflict-declarations | Service: purchase_service.list_conflict_declarations
@router.get(
    "/requirements/{requirement_id}/conflict-declarations",
    response_model=list[ConflictDeclarationOut],
)
def list_conflict_declarations(
    requirement_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.PROCUREMENT_OFFICER,
            UserRole.EVALUATOR,
            UserRole.AUDITOR,
        )
    ),
    db: Session = Depends(get_db),
) -> list[ConflictDeclarationOut]:
    return purchase_service.list_conflict_declarations(db, current_user, requirement_id)


# ------------------------ [CREATE] Route: POST /api/v1/requirements/{requirement_id}/conflict-declarations | Service: purchase_service.file_conflict_declaration
@router.post(
    "/requirements/{requirement_id}/conflict-declarations",
    response_model=ConflictDeclarationOut,
    status_code=status.HTTP_201_CREATED,
)
def file_conflict_declaration(
    requirement_id: int,
    payload: ConflictDeclarationRequest,
    current_user: User = Depends(require_roles(UserRole.EVALUATOR)),
    db: Session = Depends(get_db),
) -> ConflictDeclarationOut:
    return purchase_service.file_conflict_declaration(db, current_user, requirement_id, payload)


# ------------------------ [ACTION] Route: POST /api/v1/requirements/{requirement_id}/evaluations/submit | Service: purchase_service.submit_evaluation
@router.post(
    "/requirements/{requirement_id}/evaluations/submit",
    response_model=EvaluationSubmissionOut,
)
def submit_evaluation(
    requirement_id: int,
    current_user: User = Depends(require_roles(UserRole.EVALUATOR)),
    db: Session = Depends(get_db),
) -> EvaluationSubmissionOut:
    return purchase_service.submit_evaluation(db, current_user, requirement_id)


# ------------------------ [READ] Route: GET /api/v1/requirements/{requirement_id}/evaluations/summary | Service: purchase_service.get_evaluation_summary
@router.get(
    "/requirements/{requirement_id}/evaluations/summary",
    response_model=EvaluationSummaryOut,
)
def get_evaluation_summary(
    requirement_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.PROCUREMENT_OFFICER,
            UserRole.EVALUATOR,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> EvaluationSummaryOut:
    return purchase_service.get_evaluation_summary(db, current_user, requirement_id)


# ------------------------ [UPDATE] Route: PUT /api/v1/requirements/{requirement_id}/quotations/{quotation_id}/scores | Service: purchase_service.score_quotation | Schemas: QuotationOut, QuotationScoresUpdateRequest
@router.put(
    "/requirements/{requirement_id}/quotations/{quotation_id}/scores",
    response_model=QuotationOut,
)
def score_quotation(
    requirement_id: int,
    quotation_id: int,
    payload: QuotationScoresUpdateRequest,
    current_user: User = Depends(
        require_roles(UserRole.PROCUREMENT_OFFICER, UserRole.EVALUATOR)
    ),
    db: Session = Depends(get_db),
) -> QuotationOut:
    return purchase_service.score_quotation(
        db, current_user, requirement_id, quotation_id, payload
    )


# ------------------------ [CREATE] Route: POST /api/v1/requirements/{requirement_id}/recommend | Service: purchase_service.recommend_quotation | Schemas: PurchaseOut, RecommendRequest
@router.post(
    "/requirements/{requirement_id}/recommend",
    response_model=PurchaseOut,
    status_code=status.HTTP_201_CREATED,
)
def recommend_quotation(
    requirement_id: int,
    payload: RecommendRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> PurchaseOut:
    return purchase_service.recommend_quotation(
        db, current_user, requirement_id, payload
    )


# ------------------------ [READ] Route: GET /api/v1/purchases | Service: purchase_service.list_purchases | Schemas: PaginatedPurchasesOut
@router.get("/purchases", response_model=PaginatedPurchasesOut)
def list_purchases(
    status_filter: PurchaseStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(
        require_roles(
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> PaginatedPurchasesOut:
    result = purchase_service.list_purchases(
        db, current_user, status=status_filter, page=page, page_size=page_size
    )
    return PaginatedPurchasesOut(**result)


# ------------------------ [ACTION] Route: POST /api/v1/purchases/{purchase_id}/approve | Service: purchase_service.approve_purchase | Schemas: ApprovalDecisionRequest, PurchaseOut
@router.post("/purchases/{purchase_id}/approve", response_model=PurchaseOut)
def approve_purchase(
    purchase_id: int,
    payload: ApprovalDecisionRequest,
    current_user: User = Depends(
        require_roles(UserRole.APPROVER, UserRole.SENIOR_FINANCE_APPROVER)
    ),
    db: Session = Depends(get_db),
) -> PurchaseOut:
    return purchase_service.approve_purchase(db, current_user, purchase_id, payload)


# ------------------------ [ACTION] Route: POST /api/v1/purchases/{purchase_id}/reject | Service: purchase_service.reject_purchase | Schemas: ApprovalDecisionRequest, PurchaseOut
@router.post("/purchases/{purchase_id}/reject", response_model=PurchaseOut)
def reject_purchase(
    purchase_id: int,
    payload: ApprovalDecisionRequest,
    current_user: User = Depends(
        require_roles(UserRole.APPROVER, UserRole.SENIOR_FINANCE_APPROVER)
    ),
    db: Session = Depends(get_db),
) -> PurchaseOut:
    return purchase_service.reject_purchase(db, current_user, purchase_id, payload)


# ------------------------ [ACTION] Route: POST /api/v1/purchases/{purchase_id}/new-round | Service: purchase_service.reopen_purchase_round
@router.post("/purchases/{purchase_id}/new-round", response_model=PurchaseOut)
def reopen_purchase_round(
    purchase_id: int,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> PurchaseOut:
    return purchase_service.reopen_purchase_round(db, current_user, purchase_id)


# ------------------------ [CREATE] Route: POST /api/v1/purchases/{purchase_id}/purchase-order | Service: purchase_service.issue_purchase_order | Schemas: PurchaseOrderCreateRequest, PurchaseOrderOut
@router.post(
    "/purchases/{purchase_id}/purchase-order",
    response_model=PurchaseOrderOut,
    status_code=status.HTTP_201_CREATED,
)
def issue_purchase_order(
    purchase_id: int,
    payload: PurchaseOrderCreateRequest = Body(default_factory=PurchaseOrderCreateRequest),
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> PurchaseOrderOut:
    return purchase_service.issue_purchase_order(db, current_user, purchase_id, payload)


# ------------------------ [READ] Route: GET /api/v1/receiving-officers | Service: receiving_service.list_receiving_officers | Schemas: ReceivingOfficerOut
@router.get("/receiving-officers", response_model=list[ReceivingOfficerOut])
def list_receiving_officers(
    _: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> list[ReceivingOfficerOut]:
    return receiving_service.list_receiving_officers(db)


# ------------------------ [READ] Route: GET /api/v1/purchase-orders | Service: purchase_service.list_purchase_orders | Schemas: PaginatedPurchaseOrdersOut
@router.get("/purchase-orders", response_model=PaginatedPurchaseOrdersOut)
def list_purchase_orders(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.RECEIVING_OFFICER,
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> PaginatedPurchaseOrdersOut:
    result = purchase_service.list_purchase_orders(
        db, current_user, page=page, page_size=page_size
    )
    return PaginatedPurchaseOrdersOut(**result)


# ------------------------ [READ] Route: GET /api/v1/purchase-orders/{po_id} | Service: purchase_service.get_purchase_order | Schemas: PurchaseOrderOut
@router.get("/purchase-orders/{po_id}", response_model=PurchaseOrderOut)
def get_purchase_order(
    po_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.RECEIVING_OFFICER,
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> PurchaseOrderOut:
    return purchase_service.get_purchase_order(db, current_user, po_id)


# ------------------------ [UPDATE] Route: PATCH /api/v1/purchase-orders/{po_id}/receiving-officer | Service: receiving_service.assign_receiving_officer
@router.patch(
    "/purchase-orders/{po_id}/receiving-officer",
    response_model=PurchaseOrderOut,
)
def assign_receiving_officer(
    po_id: int,
    payload: PurchaseOrderAssignReceiverRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> PurchaseOrderOut:
    return receiving_service.assign_receiving_officer(db, current_user, po_id, payload)


# ------------------------ [ACTION] Route: POST /api/v1/purchase-orders/{po_id}/acknowledge | Service: receiving_service.acknowledge_purchase_order
@router.post("/purchase-orders/{po_id}/acknowledge", response_model=PurchaseOrderOut)
def acknowledge_purchase_order(
    po_id: int,
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> PurchaseOrderOut:
    return receiving_service.acknowledge_purchase_order(db, current_user, po_id)


# ------------------------ [ACTION] Route: POST /api/v1/purchase-orders/{po_id}/cancel | Service: receiving_service.cancel_purchase_order
@router.post("/purchase-orders/{po_id}/cancel", response_model=PurchaseOrderOut)
def cancel_purchase_order(
    po_id: int,
    payload: PurchaseOrderCancelRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> PurchaseOrderOut:
    return receiving_service.cancel_purchase_order(db, current_user, po_id, payload)


# ------------------------ [CREATE] Route: POST /api/v1/purchase-orders/{po_id}/receipts | Service: receiving_service.record_po_receipt
@router.post(
    "/purchase-orders/{po_id}/receipts",
    response_model=POReceiptOut,
    status_code=status.HTTP_201_CREATED,
)
async def record_po_receipt(
    po_id: int,
    received_on: date = Form(...),
    delivery_note_ref: str = Form(...),
    items_json: str = Form(...),
    notes: str | None = Form(None),
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles(UserRole.RECEIVING_OFFICER)),
    db: Session = Depends(get_db),
) -> POReceiptOut:
    try:
        raw = json.loads(items_json)
        items = _RECEIPT_ITEMS_ADAPTER.validate_python(raw)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message=f"Invalid items_json payload: {exc}",
        ) from exc

    return await receiving_service.record_po_receipt(
        db,
        current_user,
        po_id,
        received_on_date=received_on,
        delivery_note_ref=delivery_note_ref,
        notes=notes,
        items=items,
        evidence_file=file,
    )


# ------------------------ [READ] Route: GET /api/v1/purchase-orders/{po_id}/receipts/{receipt_id}/evidence | Service: receiving_service.get_receipt_evidence_for_download
@router.get("/purchase-orders/{po_id}/receipts/{receipt_id}/evidence")
def download_receipt_evidence(
    po_id: int,
    receipt_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.RECEIVING_OFFICER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> Response:
    rec, content = receiving_service.get_receipt_evidence_for_download(
        db, current_user, po_id, receipt_id
    )
    safe_name = rec.evidence_original_filename.replace('"', "").replace("\n", "").replace("\r", "")
    return Response(
        content=content,
        media_type=rec.evidence_content_type,
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


# ------------------------ [CREATE] Route: POST /api/v1/purchase-orders/{po_id}/discrepancies | Service: receiving_service.raise_po_discrepancy
@router.post(
    "/purchase-orders/{po_id}/discrepancies",
    response_model=PODiscrepancyOut,
    status_code=status.HTTP_201_CREATED,
)
def raise_po_discrepancy(
    po_id: int,
    payload: PODiscrepancyCreateRequest,
    current_user: User = Depends(
        require_roles(UserRole.RECEIVING_OFFICER, UserRole.PROCUREMENT_OFFICER)
    ),
    db: Session = Depends(get_db),
) -> PODiscrepancyOut:
    return receiving_service.raise_po_discrepancy(db, current_user, po_id, payload)


# ------------------------ [ACTION] Route: POST /api/v1/purchase-orders/{po_id}/discrepancies/{discrepancy_id}/resolve | Service: receiving_service.resolve_po_discrepancy
@router.post(
    "/purchase-orders/{po_id}/discrepancies/{discrepancy_id}/resolve",
    response_model=PODiscrepancyOut,
)
def resolve_po_discrepancy(
    po_id: int,
    discrepancy_id: int,
    payload: PODiscrepancyResolveRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> PODiscrepancyOut:
    return receiving_service.resolve_po_discrepancy(
        db, current_user, po_id, discrepancy_id, payload
    )


# ------------------------ [ACTION] Route: POST /api/v1/purchase-orders/{po_id}/close | Service: receiving_service.close_purchase_order
@router.post("/purchase-orders/{po_id}/close", response_model=PurchaseOrderOut)
def close_purchase_order(
    po_id: int,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> PurchaseOrderOut:
    return receiving_service.close_purchase_order(db, current_user, po_id)


# ------------------------ [ACTION] Route: POST /api/v1/purchase-orders/{po_id}/performance/rate | Service: receiving_service.rate_purchase_order
@router.post(
    "/purchase-orders/{po_id}/performance/rate",
    response_model=VendorPerformanceOut,
)
def rate_purchase_order(
    po_id: int,
    payload: VendorPerformanceRateRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> VendorPerformanceOut:
    return receiving_service.rate_purchase_order(db, current_user, po_id, payload)
