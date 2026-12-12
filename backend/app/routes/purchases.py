from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.permissions import require_roles
from app.database import get_db
from app.dbmodel.enums import PurchaseStatus, UserRole
from app.dbmodel.models import User
from app.schemas.purchase import (
    ApprovalDecisionRequest,
    PaginatedPurchaseOrdersOut,
    PaginatedPurchasesOut,
    PurchaseOrderCreateRequest,
    PurchaseOrderOut,
    PurchaseOut,
    QuotationScoresUpdateRequest,
    RecommendRequest,
)
from app.schemas.quotation import QuotationOut
from app.services import purchase_service

router = APIRouter(tags=["Evaluation, Approvals & Purchase Orders"])


@router.put(
    "/requirements/{requirement_id}/quotations/{quotation_id}/scores",
    response_model=QuotationOut,
)
def score_quotation(
    requirement_id: int,
    quotation_id: int,
    payload: QuotationScoresUpdateRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> QuotationOut:
    return purchase_service.score_quotation(
        db, current_user, requirement_id, quotation_id, payload
    )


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


@router.get("/purchases", response_model=PaginatedPurchasesOut)
def list_purchases(
    status_filter: PurchaseStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(
        require_roles(
            UserRole.APPROVER,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> PaginatedPurchasesOut:
    result = purchase_service.list_purchases(
        db, current_user, status=status_filter, page=page, page_size=page_size
    )
    return PaginatedPurchasesOut(**result)


@router.post("/purchases/{purchase_id}/approve", response_model=PurchaseOut)
def approve_purchase(
    purchase_id: int,
    payload: ApprovalDecisionRequest,
    current_user: User = Depends(require_roles(UserRole.APPROVER)),
    db: Session = Depends(get_db),
) -> PurchaseOut:
    return purchase_service.approve_purchase(db, current_user, purchase_id, payload)


@router.post("/purchases/{purchase_id}/reject", response_model=PurchaseOut)
def reject_purchase(
    purchase_id: int,
    payload: ApprovalDecisionRequest,
    current_user: User = Depends(require_roles(UserRole.APPROVER)),
    db: Session = Depends(get_db),
) -> PurchaseOut:
    return purchase_service.reject_purchase(db, current_user, purchase_id, payload)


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


@router.get("/purchase-orders", response_model=PaginatedPurchaseOrdersOut)
def list_purchase_orders(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.APPROVER,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> PaginatedPurchaseOrdersOut:
    result = purchase_service.list_purchase_orders(
        db, current_user, page=page, page_size=page_size
    )
    return PaginatedPurchaseOrdersOut(**result)


@router.get("/purchase-orders/{po_id}", response_model=PurchaseOrderOut)
def get_purchase_order(
    po_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.APPROVER,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> PurchaseOrderOut:
    return purchase_service.get_purchase_order(db, current_user, po_id)
