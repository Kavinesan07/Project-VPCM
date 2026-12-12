from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import now_utc
from app.core.config import settings
from app.core.exceptions import AppError
from app.dbmodel.base import po_number_seq
from app.dbmodel.enums import (
    ApprovalDecision,
    CriterionType,
    PurchaseStatus,
    QuotationStatus,
    RequirementStatus,
    UserRole,
)
from app.dbmodel.models import (
    AuditLog,
    EvaluationCriterion,
    Purchase,
    PurchaseApproval,
    PurchaseOrder,
    Quotation,
    QuotationScore,
    Requirement,
    User,
    Vendor,
)
from app.schemas.purchase import (
    ApprovalDecisionRequest,
    PurchaseApprovalOut,
    PurchaseOrderCreateRequest,
    PurchaseOrderOut,
    PurchaseOut,
    QuotationScoresUpdateRequest,
    RecommendRequest,
)
from app.schemas.quotation import QuotationOut
from app.services.quotation_service import (
    _to_quotation_out,
    recalculate_requirement_scores,
)


def _to_purchase_out(db: Session, purchase: Purchase) -> PurchaseOut:
    req = db.get(Requirement, purchase.requirement_id)
    q = db.get(Quotation, purchase.quotation_id)
    vendor = db.get(Vendor, q.vendor_id) if q else None
    po = db.scalar(select(PurchaseOrder).where(PurchaseOrder.purchase_id == purchase.id))

    approval_rows = db.execute(
        select(PurchaseApproval, User.full_name)
        .join(User, User.id == PurchaseApproval.approver_id)
        .where(PurchaseApproval.purchase_id == purchase.id)
        .order_by(PurchaseApproval.created_at.asc(), PurchaseApproval.id.asc())
    ).all()

    approvals_out = [
        PurchaseApprovalOut(
            id=ap.id,
            purchase_id=ap.purchase_id,
            approver_id=ap.approver_id,
            approver_name=full_name,
            decision=ap.decision,
            comment=ap.comment,
            created_at=ap.created_at,
        )
        for ap, full_name in approval_rows
    ]
    approved_count = sum(
        1 for ap, _ in approval_rows if ap.decision == ApprovalDecision.APPROVED.value
    )

    return PurchaseOut(
        id=purchase.id,
        requirement_id=purchase.requirement_id,
        requirement_title=req.title if req else None,
        quotation_id=purchase.quotation_id,
        vendor_id=q.vendor_id if q else None,
        vendor_name=vendor.legal_name if vendor else None,
        recommended_by=purchase.recommended_by,
        recommendation_reason=purchase.recommendation_reason,
        amount=purchase.amount,
        currency=purchase.currency,
        required_approvals=purchase.required_approvals,
        approvals_received=approved_count,
        status=purchase.status,
        decided_at=purchase.decided_at,
        created_at=purchase.created_at,
        updated_at=purchase.updated_at,
        approvals=approvals_out,
        purchase_order_id=po.id if po else None,
    )


def _to_po_out(db: Session, po: PurchaseOrder) -> PurchaseOrderOut:
    req = db.get(Requirement, po.requirement_id)
    vendor = db.get(Vendor, po.vendor_id)
    return PurchaseOrderOut(
        id=po.id,
        po_number=po.po_number,
        purchase_id=po.purchase_id,
        requirement_id=po.requirement_id,
        requirement_title=req.title if req else None,
        vendor_id=po.vendor_id,
        vendor_name=vendor.legal_name if vendor else None,
        unit_price=po.unit_price,
        quantity=po.quantity,
        total_amount=po.total_amount,
        currency=po.currency,
        delivery_location=po.delivery_location,
        delivery_target=po.delivery_target,
        notes=po.notes,
        issued_by=po.issued_by,
        issued_at=po.issued_at,
    )


# ---------------------------------------------------------------------------
# Evaluation & Recommendation
# ---------------------------------------------------------------------------
def score_quotation(
    db: Session,
    officer: User,
    requirement_id: int,
    quotation_id: int,
    payload: QuotationScoresUpdateRequest,
) -> QuotationOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    if req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can score quotations.",
        )

    if req.status != RequirementStatus.UNDER_EVALUATION.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Quotations can only be scored during UNDER_EVALUATION (current: {req.status}).",
        )

    q = db.scalar(
        select(Quotation).where(
            Quotation.id == quotation_id,
            Quotation.requirement_id == req.id,
            Quotation.status == QuotationStatus.SUBMITTED.value,
        )
    )
    if q is None:
        raise AppError(
            status_code=404, code="NOT_FOUND", message="Submitted quotation not found."
        )

    manual_criteria = list(
        db.scalars(
            select(EvaluationCriterion).where(
                EvaluationCriterion.requirement_id == req.id,
                EvaluationCriterion.criterion_type == CriterionType.MANUAL.value,
            )
        ).all()
    )
    manual_ids = {c.id for c in manual_criteria}
    sent_ids = [item.criterion_id for item in payload.scores]

    if len(sent_ids) != len(set(sent_ids)) or set(sent_ids) != manual_ids:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Scores must be provided for every MANUAL criterion once.",
            details=[
                {
                    "field": "scores",
                    "message": "Provide exactly one score per MANUAL criterion (PRICE is automatic).",
                }
            ],
        )

    for item in payload.scores:
        existing_score = db.scalar(
            select(QuotationScore).where(
                QuotationScore.quotation_id == q.id,
                QuotationScore.criterion_id == item.criterion_id,
            )
        )
        if existing_score is None:
            db.add(
                QuotationScore(
                    quotation_id=q.id,
                    criterion_id=item.criterion_id,
                    score=item.score,
                    justification=item.justification,
                    scored_by=officer.id,
                )
            )
        else:
            existing_score.score = item.score
            existing_score.justification = item.justification
            existing_score.scored_by = officer.id

    db.flush()
    recalculate_requirement_scores(db, req.id)

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="QUOTATION_SCORED",
            entity_type="QUOTATION",
            entity_id=str(q.id),
            details={"requirement_id": req.id, "weighted_total": str(q.weighted_total)},
        )
    )
    db.commit()
    db.refresh(q)
    return _to_quotation_out(db, q, include_scores=True)


def recommend_quotation(
    db: Session,
    officer: User,
    requirement_id: int,
    payload: RecommendRequest,
) -> PurchaseOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    if req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can recommend a quotation.",
        )

    if req.status != RequirementStatus.UNDER_EVALUATION.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot recommend from status {req.status}.",
        )

    q = db.scalar(
        select(Quotation).where(
            Quotation.id == payload.quotation_id,
            Quotation.requirement_id == req.id,
            Quotation.status == QuotationStatus.SUBMITTED.value,
        )
    )
    if q is None:
        raise AppError(
            status_code=404, code="NOT_FOUND", message="Submitted quotation not found."
        )

    # Rejected quotations cannot be recommended again (§5.3)
    prior_purchase = db.scalar(
        select(Purchase).where(
            Purchase.requirement_id == req.id,
            Purchase.quotation_id == q.id,
        )
    )
    if prior_purchase is not None:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="A previously rejected quotation cannot be recommended again.",
        )

    recalculate_requirement_scores(db, req.id)
    submitted_quotes = list(
        db.scalars(
            select(Quotation).where(
                Quotation.requirement_id == req.id,
                Quotation.status == QuotationStatus.SUBMITTED.value,
            )
        ).all()
    )

    if any(qt.weighted_total is None for qt in submitted_quotes):
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="All submitted quotations must be fully scored before recommending.",
        )

    rejected_qids = set(
        db.scalars(
            select(Purchase.quotation_id).where(
                Purchase.requirement_id == req.id,
                Purchase.status == PurchaseStatus.REJECTED.value,
            )
        ).all()
    )
    eligible_quotes = [qt for qt in submitted_quotes if qt.id not in rejected_qids]
    top_score = max(qt.weighted_total for qt in eligible_quotes if qt.weighted_total is not None)

    if q.weighted_total is not None and q.weighted_total < top_score:
        if not payload.recommendation_reason:
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Recommendation reason is required when not selecting the highest-scoring quotation.",
                details=[
                    {
                        "field": "recommendation_reason",
                        "message": "Provide a 30-1000 character reason for selecting a lower-scoring quotation.",
                    }
                ],
            )

    required_approvals = 1 if q.total_price <= settings.APPROVAL_SINGLE_LIMIT else 2
    purchase = Purchase(
        requirement_id=req.id,
        quotation_id=q.id,
        recommended_by=officer.id,
        recommendation_reason=payload.recommendation_reason,
        amount=q.total_price,
        currency=req.currency,
        required_approvals=required_approvals,
        status=PurchaseStatus.PENDING_APPROVAL.value,
    )
    db.add(purchase)
    db.flush()

    from_status = req.status
    req.status = RequirementStatus.PENDING_APPROVAL.value

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="PURCHASE_RECOMMENDED",
            entity_type="PURCHASE",
            entity_id=str(purchase.id),
            details={
                "requirement_id": req.id,
                "quotation_id": q.id,
                "amount": str(purchase.amount),
                "required_approvals": required_approvals,
                "from_status": from_status,
                "to_status": req.status,
            },
        )
    )
    db.commit()
    db.refresh(purchase)
    return _to_purchase_out(db, purchase)


# ---------------------------------------------------------------------------
# Purchases & Approvals
# ---------------------------------------------------------------------------
def list_purchases(
    db: Session,
    viewer: User,
    *,
    status: PurchaseStatus | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    stmt = select(Purchase)
    count_stmt = select(func.count()).select_from(Purchase)

    if viewer.role == UserRole.APPROVER.value:
        if viewer.approval_limit is None:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        stmt = stmt.where(
            Purchase.status == PurchaseStatus.PENDING_APPROVAL.value,
            Purchase.amount <= viewer.approval_limit,
        )
        count_stmt = count_stmt.where(
            Purchase.status == PurchaseStatus.PENDING_APPROVAL.value,
            Purchase.amount <= viewer.approval_limit,
        )
        if status is not None and status != PurchaseStatus.PENDING_APPROVAL:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
    elif status is not None:
        stmt = stmt.where(Purchase.status == status.value)
        count_stmt = count_stmt.where(Purchase.status == status.value)

    total = db.scalar(count_stmt) or 0
    rows = list(
        db.scalars(
            stmt.order_by(Purchase.created_at.desc(), Purchase.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [_to_purchase_out(db, p) for p in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def _validate_approver_action(
    db: Session, purchase: Purchase | None, approver: User
) -> Purchase:
    if purchase is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Purchase not found.")

    if purchase.status != PurchaseStatus.PENDING_APPROVAL.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Purchase cannot be decided in status {purchase.status}.",
        )

    if purchase.recommended_by == approver.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="You cannot approve or reject a purchase you recommended.",
        )

    if approver.approval_limit is None or purchase.amount > approver.approval_limit:
        raise AppError(
            status_code=403,
            code="LIMIT_EXCEEDED",
            message="Purchase amount exceeds your approval limit.",
        )

    existing = db.scalar(
        select(PurchaseApproval.id).where(
            PurchaseApproval.purchase_id == purchase.id,
            PurchaseApproval.approver_id == approver.id,
        )
    )
    if existing is not None:
        raise AppError(
            status_code=409,
            code="DUPLICATE_APPROVAL",
            message="You have already recorded a decision on this purchase.",
        )
    return purchase


def approve_purchase(
    db: Session, approver: User, purchase_id: int, payload: ApprovalDecisionRequest
) -> PurchaseOut:
    purchase = _validate_approver_action(db, db.get(Purchase, purchase_id), approver)
    req = db.get(Requirement, purchase.requirement_id)
    assert req is not None

    db.add(
        PurchaseApproval(
            purchase_id=purchase.id,
            approver_id=approver.id,
            decision=ApprovalDecision.APPROVED.value,
            comment=payload.comment,
        )
    )
    db.flush()

    approved_count = db.scalar(
        select(func.count())
        .select_from(PurchaseApproval)
        .where(
            PurchaseApproval.purchase_id == purchase.id,
            PurchaseApproval.decision == ApprovalDecision.APPROVED.value,
        )
    ) or 0

    from_status = purchase.status
    if approved_count >= purchase.required_approvals:
        purchase.status = PurchaseStatus.APPROVED.value
        purchase.decided_at = now_utc()
        req.status = RequirementStatus.APPROVED.value

    db.add(
        AuditLog(
            actor_id=approver.id,
            action="PURCHASE_APPROVED",
            entity_type="PURCHASE",
            entity_id=str(purchase.id),
            details={
                "from_status": from_status,
                "to_status": purchase.status,
                "approvals_received": approved_count,
                "required_approvals": purchase.required_approvals,
            },
        )
    )
    db.commit()
    db.refresh(purchase)
    return _to_purchase_out(db, purchase)


def reject_purchase(
    db: Session, approver: User, purchase_id: int, payload: ApprovalDecisionRequest
) -> PurchaseOut:
    purchase = _validate_approver_action(db, db.get(Purchase, purchase_id), approver)
    req = db.get(Requirement, purchase.requirement_id)
    assert req is not None

    db.add(
        PurchaseApproval(
            purchase_id=purchase.id,
            approver_id=approver.id,
            decision=ApprovalDecision.REJECTED.value,
            comment=payload.comment,
        )
    )

    from_status = purchase.status
    purchase.status = PurchaseStatus.REJECTED.value
    purchase.decided_at = now_utc()
    req.status = RequirementStatus.UNDER_EVALUATION.value

    db.add(
        AuditLog(
            actor_id=approver.id,
            action="PURCHASE_REJECTED",
            entity_type="PURCHASE",
            entity_id=str(purchase.id),
            details={
                "from_status": from_status,
                "to_status": purchase.status,
                "requirement_status": req.status,
            },
        )
    )
    db.commit()
    db.refresh(purchase)
    return _to_purchase_out(db, purchase)


# ---------------------------------------------------------------------------
# Purchase Orders
# ---------------------------------------------------------------------------
def issue_purchase_order(
    db: Session,
    officer: User,
    purchase_id: int,
    payload: PurchaseOrderCreateRequest,
) -> PurchaseOrderOut:
    purchase = db.get(Purchase, purchase_id)
    if purchase is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Purchase not found.")

    req = db.get(Requirement, purchase.requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    if req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can issue the purchase order.",
        )

    existing_po = db.scalar(
        select(PurchaseOrder.id).where(PurchaseOrder.purchase_id == purchase.id)
    )
    if existing_po is not None:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="A purchase order has already been issued for this purchase.",
        )

    if purchase.status != PurchaseStatus.APPROVED.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Purchase order can only be issued for APPROVED purchases (current: {purchase.status}).",
        )

    quotation = db.get(Quotation, purchase.quotation_id)
    if quotation is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")

    now = now_utc()
    seq_val = db.scalar(po_number_seq)
    po_number = f"PO-{now.year}-{seq_val:05d}"

    po = PurchaseOrder(
        po_number=po_number,
        purchase_id=purchase.id,
        requirement_id=req.id,
        vendor_id=quotation.vendor_id,
        unit_price=quotation.unit_price,
        quantity=quotation.quantity,
        total_amount=quotation.total_price,
        currency=req.currency,
        delivery_location=req.delivery_location or "",
        delivery_target=req.delivery_target,
        notes=payload.notes,
        issued_by=officer.id,
        issued_at=now,
    )
    db.add(po)
    db.flush()

    from_status = req.status
    req.status = RequirementStatus.ORDERED.value

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="PO_ISSUED",
            entity_type="PURCHASE_ORDER",
            entity_id=str(po.id),
            details={
                "po_number": po.po_number,
                "purchase_id": purchase.id,
                "total_amount": str(po.total_amount),
                "from_status": from_status,
                "to_status": req.status,
            },
        )
    )
    db.commit()
    db.refresh(po)
    return _to_po_out(db, po)


def list_purchase_orders(
    db: Session,
    viewer: User,
    *,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    stmt = select(PurchaseOrder)
    count_stmt = select(func.count()).select_from(PurchaseOrder)

    if viewer.role == UserRole.VENDOR.value:
        if not viewer.vendor_id:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        stmt = stmt.where(PurchaseOrder.vendor_id == viewer.vendor_id)
        count_stmt = count_stmt.where(PurchaseOrder.vendor_id == viewer.vendor_id)

    total = db.scalar(count_stmt) or 0
    rows = list(
        db.scalars(
            stmt.order_by(PurchaseOrder.issued_at.desc(), PurchaseOrder.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [_to_po_out(db, po) for po in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def get_purchase_order(db: Session, viewer: User, po_id: int) -> PurchaseOrderOut:
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Purchase order not found.")

    if viewer.role == UserRole.VENDOR.value and viewer.vendor_id != po.vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Purchase order not found.")

    return _to_po_out(db, po)
