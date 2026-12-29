from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import now_utc
from app.core.exceptions import AppError
from app.core.permissions import raise_sod_error
from app.core.rbac import get_approval_requirement_for_amount, get_user_role_names
from app.dbmodel.base import po_number_seq
from app.dbmodel.enums import (
    ApprovalDecision,
    CriterionType,
    DiscrepancyStatus,
    PurchaseOrderStatus,
    PurchaseStatus,
    QuotationStatus,
    RequirementStatus,
    UserRole,
    VendorStatus,
)
from app.dbmodel.models import (
    AuditLog,
    Category,
    ConflictDeclaration,
    EvaluationCriterion,
    EvaluationSubmission,
    PODiscrepancy,
    POReceipt,
    POReceiptItem,
    Purchase,
    PurchaseApproval,
    PurchaseOrder,
    PurchaseOrderItem,
    Quotation,
    QuotationItem,
    QuotationScore,
    Requirement,
    RequirementEvaluator,
    RequirementItem,
    Role,
    User,
    UserRoleLink,
    Vendor,
    VendorPerformance,
)
from app.schemas.purchase import (
    AddEvaluatorRequest,
    ApprovalDecisionRequest,
    AssignEvaluatorsRequest,
    ConflictDeclarationOut,
    ConflictDeclarationRequest,
    EvaluationRankingOut,
    EvaluationSubmissionOut,
    EvaluationSummaryOut,
    EvaluatorAssignmentOut,
    EvaluatorOptionOut,
    PODiscrepancyOut,
    POReceiptItemOut,
    POReceiptOut,
    PurchaseApprovalOut,
    PurchaseOrderCreateRequest,
    PurchaseOrderItemOut,
    PurchaseOrderOut,
    PurchaseOut,
    QuotationScoresUpdateRequest,
    RecommendRequest,
    VendorPerformanceOut,
)
from app.schemas.quotation import QuotationOut
from app.services.notification_service import (
    get_active_user_ids_for_role,
    get_vendor_user_ids,
    notify_users,
)
from app.services.quotation_service import (
    _to_quotation_out,
    get_evaluator_conflicts,
    recalculate_requirement_scores,
)

ELIGIBLE_VENDOR_STATUSES = {
    VendorStatus.ACTIVE.value,
    VendorStatus.APPROVED.value,
}


# ------------------------------------- Internal helper (_to_purchase_out) | Used by: purchase_service
def _to_purchase_out(db: Session, purchase: Purchase) -> PurchaseOut:
    req = db.get(Requirement, purchase.requirement_id)
    q = db.get(Quotation, purchase.quotation_id)
    vendor = db.get(Vendor, q.vendor_id) if q else None
    po = db.scalar(select(PurchaseOrder).where(PurchaseOrder.purchase_id == purchase.id))

    approval_rows = db.execute(
        select(PurchaseApproval, User.full_name)
        .join(User, User.id == PurchaseApproval.approver_id)
        .where(
            PurchaseApproval.purchase_id == purchase.id,
            PurchaseApproval.approval_round == purchase.approval_round,
        )
        .order_by(PurchaseApproval.created_at.asc(), PurchaseApproval.id.asc())
    ).all()

    approvals_out = [
        PurchaseApprovalOut(
            id=ap.id,
            purchase_id=ap.purchase_id,
            approval_round=ap.approval_round,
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
        vendor_status=vendor.status if vendor else None,
        recommended_by=purchase.recommended_by,
        recommendation_reason=purchase.recommendation_reason,
        amount=purchase.amount,
        currency=purchase.currency,
        required_approvals=purchase.required_approvals,
        approval_policy_version=purchase.approval_policy_version,
        approval_round=purchase.approval_round,
        requires_senior_finance=purchase.requires_senior_finance,
        approvals_received=approved_count,
        status=purchase.status,
        decided_at=purchase.decided_at,
        created_at=purchase.created_at,
        updated_at=purchase.updated_at,
        approvals=approvals_out,
        purchase_order_id=po.id if po else None,
    )


# ------------------------------------- Internal helper (_to_po_out) | Used by: purchase_service, receiving_service
def _to_po_out(db: Session, po: PurchaseOrder, *, hide_officer_comment: bool = False) -> PurchaseOrderOut:
    req = db.get(Requirement, po.requirement_id)
    cat = db.get(Category, req.category_id) if req else None
    tolerance = cat.over_delivery_tolerance_pct if cat else Decimal("0.00")
    vendor = db.get(Vendor, po.vendor_id)
    receiver = db.get(User, po.receiving_officer_id) if po.receiving_officer_id else None

    po_items = list(
        db.scalars(
            select(PurchaseOrderItem)
            .where(PurchaseOrderItem.purchase_order_id == po.id)
            .order_by(PurchaseOrderItem.id.asc())
        ).all()
    )

    receipt_rows = list(
        db.scalars(
            select(POReceipt)
            .where(POReceipt.purchase_order_id == po.id)
            .order_by(POReceipt.created_at.asc(), POReceipt.id.asc())
        ).all()
    )
    discrepancy_rows = list(
        db.scalars(
            select(PODiscrepancy)
            .where(PODiscrepancy.purchase_order_id == po.id)
            .order_by(PODiscrepancy.created_at.asc(), PODiscrepancy.id.asc())
        ).all()
    )

    accepted_by_item: dict[int, int] = {}
    written_off_by_item: dict[int, int] = {}
    receipts_out: list[POReceiptOut] = []

    item_desc_map = {it.id: it.description for it in po_items}
    for rec in receipt_rows:
        rec_by = db.get(User, rec.received_by)
        ritems = list(
            db.scalars(
                select(POReceiptItem)
                .where(POReceiptItem.receipt_id == rec.id)
                .order_by(POReceiptItem.id.asc())
            ).all()
        )
        ritems_out: list[POReceiptItemOut] = []
        for ri in ritems:
            accepted_by_item[ri.po_item_id] = (
                accepted_by_item.get(ri.po_item_id, 0) + ri.accepted_qty
            )
            ritems_out.append(
                POReceiptItemOut(
                    id=ri.id,
                    receipt_id=ri.receipt_id,
                    po_item_id=ri.po_item_id,
                    description=item_desc_map.get(ri.po_item_id),
                    received_qty=ri.received_qty,
                    accepted_qty=ri.accepted_qty,
                    rejected_qty=ri.rejected_qty,
                    damaged_qty=ri.damaged_qty,
                )
            )
        receipts_out.append(
            POReceiptOut(
                id=rec.id,
                purchase_order_id=rec.purchase_order_id,
                received_by=rec.received_by,
                received_by_name=rec_by.full_name if rec_by else None,
                received_on=rec.received_on,
                delivery_note_ref=rec.delivery_note_ref,
                notes=rec.notes,
                evidence_original_filename=rec.evidence_original_filename,
                evidence_content_type=rec.evidence_content_type,
                evidence_file_size=rec.evidence_file_size,
                created_at=rec.created_at,
                items=ritems_out,
            )
        )

    for disc in discrepancy_rows:
        if disc.po_item_id is not None and disc.status == DiscrepancyStatus.RESOLVED.value:
            written_off_by_item[disc.po_item_id] = (
                written_off_by_item.get(disc.po_item_id, 0) + disc.written_off_qty
            )

    items_out: list[PurchaseOrderItemOut] = []
    for it in po_items:
        acc = accepted_by_item.get(it.id, 0)
        wo = written_off_by_item.get(it.id, 0)
        outstanding = max(0, it.ordered_qty - acc - wo)
        max_allowed = int(
            (Decimal(it.ordered_qty) * (Decimal(100) + tolerance)) // Decimal(100)
        )
        items_out.append(
            PurchaseOrderItemOut(
                id=it.id,
                purchase_order_id=it.purchase_order_id,
                requirement_item_id=it.requirement_item_id,
                description=it.description,
                unit_price=it.unit_price,
                ordered_qty=it.ordered_qty,
                total_amount=it.total_amount,
                accepted_qty=acc,
                written_off_qty=wo,
                outstanding_qty=outstanding,
                over_delivery_tolerance_pct=tolerance,
                max_allowed_qty=max_allowed,
            )
        )

    discs_out = [
        PODiscrepancyOut(
            id=d.id,
            purchase_order_id=d.purchase_order_id,
            receipt_id=d.receipt_id,
            po_item_id=d.po_item_id,
            discrepancy_type=d.discrepancy_type,
            description=d.description,
            status=d.status,
            resolution=d.resolution,
            resolution_comment=d.resolution_comment,
            credit_amount=d.credit_amount,
            written_off_qty=d.written_off_qty,
            raised_by=d.raised_by,
            resolved_by=d.resolved_by,
            resolved_at=d.resolved_at,
            created_at=d.created_at,
        )
        for d in discrepancy_rows
    ]

    perf = db.scalar(
        select(VendorPerformance).where(VendorPerformance.purchase_order_id == po.id)
    )
    perf_out = None
    if perf is not None:
        perf_out = VendorPerformanceOut(
            id=perf.id,
            purchase_order_id=perf.purchase_order_id,
            vendor_id=perf.vendor_id,
            on_time=perf.on_time,
            quality_rate=perf.quality_rate,
            discrepancy_count=perf.discrepancy_count,
            officer_rating=perf.officer_rating,
            officer_comment=None if hide_officer_comment else perf.officer_comment,
            rated_by=perf.rated_by,
            rated_at=perf.rated_at,
            created_at=perf.created_at,
        )

    now = now_utc()
    ack_overdue = bool(
        po.status == PurchaseOrderStatus.ISSUED.value
        and po.acknowledged_at is None
        and (now - po.issued_at).total_seconds() > 5 * 86400
    )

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
        status=po.status,
        receiving_officer_id=po.receiving_officer_id,
        receiving_officer_name=receiver.full_name if receiver else None,
        acknowledged_at=po.acknowledged_at,
        acknowledgement_overdue=ack_overdue,
        cancelled_at=po.cancelled_at,
        cancel_reason=po.cancel_reason,
        closed_at=po.closed_at,
        issued_by=po.issued_by,
        issued_at=po.issued_at,
        items=items_out,
        receipts=receipts_out,
        discrepancies=discs_out,
        performance=perf_out,
    )


# ---------------------------------------------------------------------------
# Evaluation Panel & Conflict of Interest (P2-8)
# ---------------------------------------------------------------------------
# ---------------------- Internal helper (_build_evaluator_assignments) | Used by: list_evaluators, get_evaluation_summary
def _build_evaluator_assignments(
    db: Session, requirement_id: int
) -> list[EvaluatorAssignmentOut]:
    rows = db.execute(
        select(RequirementEvaluator, User)
        .join(User, User.id == RequirementEvaluator.evaluator_id)
        .where(RequirementEvaluator.requirement_id == requirement_id)
        .order_by(RequirementEvaluator.id.asc())
    ).all()

    out: list[EvaluatorAssignmentOut] = []
    for link, user in rows:
        has_declared, conflicted_ids = get_evaluator_conflicts(
            db, requirement_id, link.evaluator_id
        )
        decls = list(
            db.scalars(
                select(ConflictDeclaration).where(
                    ConflictDeclaration.requirement_id == requirement_id,
                    ConflictDeclaration.evaluator_id == link.evaluator_id,
                )
            ).all()
        )
        sub = db.scalar(
            select(EvaluationSubmission).where(
                EvaluationSubmission.requirement_id == requirement_id,
                EvaluationSubmission.evaluator_id == link.evaluator_id,
            )
        )
        out.append(
            EvaluatorAssignmentOut(
                id=link.id,
                requirement_id=link.requirement_id,
                evaluator_id=link.evaluator_id,
                evaluator_name=user.full_name,
                evaluator_email=user.email,
                has_declared=has_declared,
                has_conflict=any(d.has_conflict for d in decls) if has_declared else None,
                conflicted_vendor_ids=sorted(conflicted_ids),
                submitted=sub is not None,
                submitted_at=sub.submitted_at if sub else None,
                created_at=link.created_at,
            )
        )
    return out


# ------------------------- Used by routes: GET /api/v1/evaluators (purchases.py) [READ]
def list_available_evaluators(db: Session) -> list[EvaluatorOptionOut]:
    linked_user_ids = (
        select(UserRoleLink.user_id)
        .join(Role, Role.id == UserRoleLink.role_id)
        .where(Role.name == UserRole.EVALUATOR.value)
    )
    users = list(
        db.scalars(
            select(User)
            .where(
                User.is_active,
                or_(
                    User.role == UserRole.EVALUATOR.value,
                    User.id.in_(linked_user_ids),
                ),
            )
            .order_by(User.full_name.asc(), User.id.asc())
        ).all()
    )
    return [EvaluatorOptionOut.model_validate(u) for u in users]


# ------------------------- Used by routes: GET /api/v1/requirements/{requirement_id}/evaluators (purchases.py) [READ]
def list_evaluators(
    db: Session, viewer: User, requirement_id: int
) -> list[EvaluatorAssignmentOut]:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")
    return _build_evaluator_assignments(db, req.id)


# --------------------- Internal helper (_validate_evaluator_user) | Used by: assign_evaluators, add_evaluator
def _validate_evaluator_user(db: Session, req: Requirement, evaluator_id: int) -> User:
    user = db.get(User, evaluator_id)
    if user is None or not user.is_active:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message=f"Evaluator user {evaluator_id} not found or inactive.",
        )
    if user.id == req.created_by:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="The requirement owner cannot be assigned as an evaluator.",
        )
    roles = get_user_role_names(db, user)
    if UserRole.EVALUATOR.value not in roles:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message=f"User {user.email} does not have the EVALUATOR role.",
        )
    return user


# ------------------------- Used by routes: PUT /api/v1/requirements/{requirement_id}/evaluators (purchases.py) [UPDATE]
def assign_evaluators(
    db: Session,
    officer: User,
    requirement_id: int,
    payload: AssignEvaluatorsRequest,
) -> list[EvaluatorAssignmentOut]:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")
    if req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can assign evaluators.",
        )
    if req.status != RequirementStatus.DRAFT.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Evaluation panel can only be replaced while requirement is in DRAFT.",
        )

    for eid in payload.evaluator_ids:
        _validate_evaluator_user(db, req, eid)

    db.execute(
        delete(RequirementEvaluator).where(
            RequirementEvaluator.requirement_id == req.id
        )
    )
    db.flush()

    for eid in payload.evaluator_ids:
        db.add(
            RequirementEvaluator(
                requirement_id=req.id,
                evaluator_id=eid,
                assigned_by=officer.id,
            )
        )
    db.flush()

    if payload.evaluator_ids:
        notify_users(
            db,
            user_ids=payload.evaluator_ids,
            event_type="EVALUATION_ASSIGNED",
            title="Assigned to evaluation panel",
            message=f"You have been assigned to the evaluation panel for '{req.title}'.",
            entity_type="REQUIREMENT",
            entity_id=req.id,
        )
    db.add(
        AuditLog(
            actor_id=officer.id,
            action="EVALUATION_PANEL_ASSIGNED",
            entity_type="REQUIREMENT",
            entity_id=str(req.id),
            details={"evaluator_ids": payload.evaluator_ids},
        )
    )
    db.commit()
    return _build_evaluator_assignments(db, req.id)


# ------------------------ Used by routes: POST /api/v1/requirements/{requirement_id}/evaluators (purchases.py) [CREATE]
def add_evaluator(
    db: Session,
    officer: User,
    requirement_id: int,
    payload: AddEvaluatorRequest,
) -> EvaluatorAssignmentOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")
    if req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can add evaluators.",
        )
    if req.status not in {
        RequirementStatus.DRAFT.value,
        RequirementStatus.UNDER_EVALUATION.value,
    }:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot add evaluators in status {req.status}.",
        )

    _validate_evaluator_user(db, req, payload.evaluator_id)
    existing = db.scalar(
        select(RequirementEvaluator).where(
            RequirementEvaluator.requirement_id == req.id,
            RequirementEvaluator.evaluator_id == payload.evaluator_id,
        )
    )
    if existing is not None:
        raise AppError(
            status_code=409,
            code="DUPLICATE_EVALUATOR",
            message="Evaluator is already assigned to this requirement.",
        )

    current_count = (
        db.scalar(
            select(func.count())
            .select_from(RequirementEvaluator)
            .where(RequirementEvaluator.requirement_id == req.id)
        )
        or 0
    )
    if req.status == RequirementStatus.DRAFT.value and current_count >= 3:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Draft panel cannot exceed 3 evaluators.",
        )

    link = RequirementEvaluator(
        requirement_id=req.id,
        evaluator_id=payload.evaluator_id,
        assigned_by=officer.id,
    )
    db.add(link)
    db.flush()

    notify_users(
        db,
        user_ids=[payload.evaluator_id],
        event_type="EVALUATION_ASSIGNED",
        title="Assigned to evaluation panel",
        message=f"You have been added to the evaluation panel for '{req.title}'.",
        entity_type="REQUIREMENT",
        entity_id=req.id,
    )
    db.add(
        AuditLog(
            actor_id=officer.id,
            action="EVALUATOR_ADDED",
            entity_type="REQUIREMENT",
            entity_id=str(req.id),
            details={"evaluator_id": payload.evaluator_id},
        )
    )
    db.commit()
    return next(
        a
        for a in _build_evaluator_assignments(db, req.id)
        if a.evaluator_id == payload.evaluator_id
    )


# ----------------- Used by routes: GET /api/v1/requirements/{requirement_id}/conflict-declarations (purchases.py) [READ]
def list_conflict_declarations(
    db: Session, viewer: User, requirement_id: int
) -> list[ConflictDeclarationOut]:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    viewer_roles = get_user_role_names(db, viewer)
    stmt = (
        select(ConflictDeclaration, User.full_name)
        .join(User, User.id == ConflictDeclaration.evaluator_id)
        .where(ConflictDeclaration.requirement_id == req.id)
        .order_by(ConflictDeclaration.created_at.asc(), ConflictDeclaration.id.asc())
    )
    if (
        UserRole.EVALUATOR.value in viewer_roles
        and req.created_by != viewer.id
        and UserRole.AUDITOR.value not in viewer_roles
    ):
        stmt = stmt.where(ConflictDeclaration.evaluator_id == viewer.id)

    rows = db.execute(stmt).all()
    return [
        ConflictDeclarationOut(
            id=d.id,
            requirement_id=d.requirement_id,
            evaluator_id=d.evaluator_id,
            evaluator_name=full_name,
            has_conflict=d.has_conflict,
            conflicted_vendor_ids=list(d.conflicted_vendor_ids or []),
            statement_confirmed=d.statement_confirmed,
            notes=d.notes,
            created_at=d.created_at,
        )
        for d, full_name in rows
    ]


# ---------------- Used by routes: POST /api/v1/requirements/{requirement_id}/conflict-declarations (purchases.py) [CREATE]
def file_conflict_declaration(
    db: Session,
    evaluator: User,
    requirement_id: int,
    payload: ConflictDeclarationRequest,
) -> ConflictDeclarationOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    assigned = db.scalar(
        select(RequirementEvaluator.id).where(
            RequirementEvaluator.requirement_id == req.id,
            RequirementEvaluator.evaluator_id == evaluator.id,
        )
    )
    if assigned is None:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="You are not assigned to the evaluation panel for this requirement.",
        )

    if req.status != RequirementStatus.UNDER_EVALUATION.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Conflict declarations can only be filed while requirement is UNDER_EVALUATION.",
        )

    decl = ConflictDeclaration(
        requirement_id=req.id,
        evaluator_id=evaluator.id,
        has_conflict=payload.has_conflict,
        conflicted_vendor_ids=list(payload.conflicted_vendor_ids),
        statement_confirmed=payload.statement_confirmed,
        notes=payload.notes,
    )
    db.add(decl)
    db.flush()

    # If new conflict vendors were declared, invalidate/delete scores by this evaluator for those vendors
    invalidated_quotes = 0
    if payload.conflicted_vendor_ids:
        conflicted_qids = list(
            db.scalars(
                select(Quotation.id).where(
                    Quotation.requirement_id == req.id,
                    Quotation.vendor_id.in_(payload.conflicted_vendor_ids),
                )
            ).all()
        )
        if conflicted_qids:
            res = db.execute(
                delete(QuotationScore).where(
                    QuotationScore.quotation_id.in_(conflicted_qids),
                    QuotationScore.scored_by == evaluator.id,
                )
            )
            invalidated_quotes = int(res.rowcount or 0)
        db.flush()
        recalculate_requirement_scores(db, req.id)

    if decl.has_conflict:
        notify_users(
            db,
            user_ids=[req.created_by],
            event_type="CONFLICT_DECLARED",
            title="Conflict of Interest Declared",
            message=f"{evaluator.full_name or evaluator.email} declared a conflict on '{req.title}'.",
            entity_type="REQUIREMENT",
            entity_id=req.id,
        )

    db.add(
        AuditLog(
            actor_id=evaluator.id,
            action="CONFLICT_DECLARED",
            entity_type="REQUIREMENT",
            entity_id=str(req.id),
            details={
                "has_conflict": decl.has_conflict,
                "conflicted_vendor_ids": decl.conflicted_vendor_ids,
                "invalidated_score_rows": invalidated_quotes,
            },
        )
    )
    db.commit()
    db.refresh(decl)
    return ConflictDeclarationOut(
        id=decl.id,
        requirement_id=decl.requirement_id,
        evaluator_id=decl.evaluator_id,
        evaluator_name=evaluator.full_name,
        has_conflict=decl.has_conflict,
        conflicted_vendor_ids=list(decl.conflicted_vendor_ids or []),
        statement_confirmed=decl.statement_confirmed,
        notes=decl.notes,
        created_at=decl.created_at,
    )


# ------------------------- Used by routes: POST /api/v1/requirements/{requirement_id}/evaluations/submit (purchases.py) [ACTION]
def submit_evaluation(
    db: Session, evaluator: User, requirement_id: int
) -> EvaluationSubmissionOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    assigned = db.scalar(
        select(RequirementEvaluator.id).where(
            RequirementEvaluator.requirement_id == req.id,
            RequirementEvaluator.evaluator_id == evaluator.id,
        )
    )
    if assigned is None:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="You are not assigned to the evaluation panel for this requirement.",
        )

    if req.status != RequirementStatus.UNDER_EVALUATION.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Evaluations can only be submitted during UNDER_EVALUATION (current: {req.status}).",
        )

    has_declared, conflicted_vendors = get_evaluator_conflicts(db, req.id, evaluator.id)
    if not has_declared:
        raise AppError(
            status_code=403,
            code="DECLARATION_REQUIRED",
            message="Submit a conflict-of-interest declaration first.",
        )

    existing_sub = db.scalar(
        select(EvaluationSubmission).where(
            EvaluationSubmission.requirement_id == req.id,
            EvaluationSubmission.evaluator_id == evaluator.id,
        )
    )
    if existing_sub is not None:
        raise AppError(
            status_code=409,
            code="ALREADY_SUBMITTED",
            message="Your evaluation scores are already submitted and locked.",
        )

    manual_ids = set(
        db.scalars(
            select(EvaluationCriterion.id).where(
                EvaluationCriterion.requirement_id == req.id,
                EvaluationCriterion.criterion_type == CriterionType.MANUAL.value,
            )
        ).all()
    )
    submitted_quotes = list(
        db.scalars(
            select(Quotation).where(
                Quotation.requirement_id == req.id,
                Quotation.status == QuotationStatus.SUBMITTED.value,
            )
        ).all()
    )
    visible_quotes = [q for q in submitted_quotes if q.vendor_id not in conflicted_vendors]

    for q in visible_quotes:
        scored_cids = set(
            db.scalars(
                select(QuotationScore.criterion_id).where(
                    QuotationScore.quotation_id == q.id,
                    QuotationScore.scored_by == evaluator.id,
                )
            ).all()
        )
        if not manual_ids.issubset(scored_cids):
            raise AppError(
                status_code=409,
                code="INCOMPLETE_EVALUATION",
                message="Score all non-conflicted submitted quotations before submitting.",
            )

    sub = EvaluationSubmission(
        requirement_id=req.id,
        evaluator_id=evaluator.id,
    )
    db.add(sub)
    db.flush()
    recalculate_requirement_scores(db, req.id)

    total_panel = (
        db.scalar(
            select(func.count())
            .select_from(RequirementEvaluator)
            .where(RequirementEvaluator.requirement_id == req.id)
        )
        or 0
    )
    submitted_count = (
        db.scalar(
            select(func.count())
            .select_from(EvaluationSubmission)
            .where(EvaluationSubmission.requirement_id == req.id)
        )
        or 0
    )
    evaluator_label = evaluator.full_name or evaluator.email
    all_done = total_panel > 0 and submitted_count >= total_panel
    notify_users(
        db,
        user_ids=[req.created_by],
        event_type="EVALUATION_COMPLETED" if all_done else "EVALUATION_SUBMITTED",
        title="All Evaluations Completed" if all_done else "Evaluation Submitted",
        message=(
            f"{evaluator_label} submitted final scores ({submitted_count}/{total_panel}) for '{req.title}'. Ready to recommend!"
            if all_done
            else f"{evaluator_label} submitted evaluation scores ({submitted_count}/{total_panel}) for '{req.title}'."
        ),
        entity_type="REQUIREMENT",
        entity_id=req.id,
    )

    db.add(
        AuditLog(
            actor_id=evaluator.id,
            action="EVALUATION_SUBMITTED",
            entity_type="REQUIREMENT",
            entity_id=str(req.id),
            details={"evaluator_id": evaluator.id, "quotes_scored": len(visible_quotes)},
        )
    )
    db.commit()
    db.refresh(sub)
    return EvaluationSubmissionOut.model_validate(sub)


# ---------------------- Used by routes: GET /api/v1/requirements/{requirement_id}/evaluations/summary (purchases.py) [READ]
def get_evaluation_summary(
    db: Session, viewer: User, requirement_id: int
) -> EvaluationSummaryOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    evaluators = _build_evaluator_assignments(db, req.id)
    declarations = list_conflict_declarations(db, viewer, req.id)
    panel_assigned = len(evaluators) > 0
    warnings: list[str] = []

    if panel_assigned:
        missing_decl = [e.evaluator_name or str(e.evaluator_id) for e in evaluators if not e.has_declared]
        if missing_decl:
            warnings.append(
                f"Awaiting conflict declaration from: {', '.join(missing_decl)}."
            )
        missing_sub = [e.evaluator_name or str(e.evaluator_id) for e in evaluators if not e.submitted]
        if missing_sub:
            warnings.append(
                f"Awaiting submitted scores from: {', '.join(missing_sub)}."
            )

    submitted_quotes = list(
        db.scalars(
            select(Quotation).where(
                Quotation.requirement_id == req.id,
                Quotation.status == QuotationStatus.SUBMITTED.value,
            )
        ).all()
    )
    manual_ids = set(
        db.scalars(
            select(EvaluationCriterion.id).where(
                EvaluationCriterion.requirement_id == req.id,
                EvaluationCriterion.criterion_type == CriterionType.MANUAL.value,
            )
        ).all()
    )

    eval_ids = {e.evaluator_id for e in evaluators}
    submitted_eval_ids = {e.evaluator_id for e in evaluators if e.submitted}
    conflicts_map = {e.evaluator_id: set(e.conflicted_vendor_ids) for e in evaluators}

    raw_ranks: list[dict[str, Any]] = []
    insufficient_eval_quotes = False
    for q in submitted_quotes:
        v = db.get(Vendor, q.vendor_id)
        if panel_assigned:
            non_conf_evals = {
                eid for eid in eval_ids if q.vendor_id not in conflicts_map.get(eid, set())
            }
            if len(non_conf_evals) < 1:
                insufficient_eval_quotes = True
                warnings.append(
                    f"Quotation #{q.id} ({v.legal_name if v else q.vendor_id}) has 0 non-conflicted evaluators; add an unconflicted evaluator."
                )
            scored_evals = 0
            for eid in non_conf_evals & submitted_eval_ids:
                cids = set(
                    db.scalars(
                        select(QuotationScore.criterion_id).where(
                            QuotationScore.quotation_id == q.id,
                            QuotationScore.scored_by == eid,
                        )
                    ).all()
                )
                if manual_ids.issubset(cids):
                    scored_evals += 1
            non_conf_count = len(non_conf_evals)
        else:
            non_conf_count = 1
            scored_evals = 1 if q.weighted_total is not None else 0

        raw_ranks.append(
            {
                "quotation_id": q.id,
                "vendor_id": q.vendor_id,
                "vendor_name": v.legal_name if v else None,
                "total_price": q.total_price,
                "price_score": q.price_score,
                "weighted_total": q.weighted_total,
                "submitted_at": q.submitted_at,
                "non_conflicted_evaluator_count": non_conf_count,
                "scored_evaluator_count": scored_evals,
            }
        )

    # Sort by weighted_total DESC (None last), then total_price ASC, then submitted_at ASC (P2-8 ties)
    raw_ranks.sort(
        key=lambda r: (
            0 if r["weighted_total"] is not None else 1,
            -(r["weighted_total"] or Decimal(0)),
            r["total_price"],
            r["submitted_at"].timestamp() if r["submitted_at"] else float("inf"),
            r["quotation_id"],
        )
    )

    rankings: list[EvaluationRankingOut] = []
    for idx, row in enumerate(raw_ranks):
        tied = False
        if (
            idx + 1 < len(raw_ranks)
            and row["weighted_total"] is not None
            and row["weighted_total"] == raw_ranks[idx + 1]["weighted_total"]
        ):
            tied = True
        rankings.append(
            EvaluationRankingOut(
                rank=idx + 1,
                tied_with_next=tied,
                **row,
            )
        )

    all_submitted = all(e.submitted for e in evaluators) if panel_assigned else True
    all_scored = all(q.weighted_total is not None for q in submitted_quotes) if submitted_quotes else False
    ready = (
        bool(submitted_quotes)
        and all_scored
        and (
            (not panel_assigned)
            or (all_submitted and not insufficient_eval_quotes)
        )
    )

    return EvaluationSummaryOut(
        requirement_id=req.id,
        panel_assigned=panel_assigned,
        evaluators=evaluators,
        declarations=declarations,
        all_submitted=all_submitted,
        ready_to_recommend=ready,
        warnings=warnings,
        rankings=rankings,
    )


# ---------------------------------------------------------------------------
# Evaluation & Recommendation
# ---------------------------------------------------------------------------
# ------------------------ Used by routes: PUT /api/v1/requirements/{requirement_id}/quotations/{quotation_id}/scores (purchases.py) [UPDATE]
def score_quotation(
    db: Session,
    scorer: User,
    requirement_id: int,
    quotation_id: int,
    payload: QuotationScoresUpdateRequest,
) -> QuotationOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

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

    panel_evaluators = set(
        db.scalars(
            select(RequirementEvaluator.evaluator_id).where(
                RequirementEvaluator.requirement_id == req.id
            )
        ).all()
    )
    scorer_roles = get_user_role_names(db, scorer)

    if panel_evaluators:
        if UserRole.EVALUATOR.value not in scorer_roles or scorer.id not in panel_evaluators:
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="Only assigned panel evaluators can score quotations when an evaluation panel is configured.",
            )
        has_declared, conflicted_vendors = get_evaluator_conflicts(db, req.id, scorer.id)
        if not has_declared:
            raise AppError(
                status_code=403,
                code="DECLARATION_REQUIRED",
                message="Submit a conflict-of-interest declaration before scoring quotations.",
            )
        if q.vendor_id in conflicted_vendors:
            raise AppError(status_code=404, code="NOT_FOUND", message="Submitted quotation not found.")
        locked = db.scalar(
            select(EvaluationSubmission.id).where(
                EvaluationSubmission.requirement_id == req.id,
                EvaluationSubmission.evaluator_id == scorer.id,
            )
        )
        if locked is not None:
            raise AppError(
                status_code=409,
                code="ALREADY_SUBMITTED",
                message="Your evaluation has been submitted and locked.",
            )
    else:
        # Phase 1 backward compatibility when no panel is assigned
        if req.created_by != scorer.id:
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="Only the requirement owner can score quotations.",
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
        score_stmt = select(QuotationScore).where(
            QuotationScore.quotation_id == q.id,
            QuotationScore.criterion_id == item.criterion_id,
        )
        if panel_evaluators:
            score_stmt = score_stmt.where(QuotationScore.scored_by == scorer.id)
        existing_score = db.scalar(score_stmt)
        if existing_score is None:
            db.add(
                QuotationScore(
                    quotation_id=q.id,
                    criterion_id=item.criterion_id,
                    score=item.score,
                    justification=item.justification,
                    scored_by=scorer.id,
                )
            )
        else:
            existing_score.score = item.score
            existing_score.justification = item.justification
            existing_score.scored_by = scorer.id

    db.flush()
    recalculate_requirement_scores(db, req.id)

    db.add(
        AuditLog(
            actor_id=scorer.id,
            action="QUOTATION_SCORED",
            entity_type="QUOTATION",
            entity_id=str(q.id),
            details={"requirement_id": req.id, "weighted_total": str(q.weighted_total)},
        )
    )
    db.commit()
    db.refresh(q)
    return _to_quotation_out(db, q, include_scores=True)


# --------------------------------- Used by routes: POST /api/v1/requirements/{requirement_id}/recommend (purchases.py) [CREATE]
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

    vendor = db.get(Vendor, q.vendor_id)
    if vendor is None or vendor.status not in ELIGIBLE_VENDOR_STATUSES:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Vendor in status {vendor.status if vendor else 'UNKNOWN'} cannot be recommended.",
        )

    prior_purchase = db.scalar(
        select(Purchase).where(
            Purchase.requirement_id == req.id,
            Purchase.quotation_id == q.id,
        )
    )
    if prior_purchase is not None and not (
        payload.new_round and prior_purchase.status == PurchaseStatus.REJECTED.value
    ):
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="A previously rejected quotation cannot be recommended again.",
        )

    # Check evaluation panel completeness when a panel is assigned
    panel_evaluators = list(
        db.scalars(
            select(RequirementEvaluator.evaluator_id).where(
                RequirementEvaluator.requirement_id == req.id
            )
        ).all()
    )
    if panel_evaluators:
        submitted_eval_ids = set(
            db.scalars(
                select(EvaluationSubmission.evaluator_id).where(
                    EvaluationSubmission.requirement_id == req.id
                )
            ).all()
        )
        if not set(panel_evaluators).issubset(submitted_eval_ids):
            raise AppError(
                status_code=409,
                code="EVALUATION_INCOMPLETE",
                message="All assigned evaluators must submit their scores before recommending.",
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

    if panel_evaluators:
        conflicts_by_eval = {
            eid: get_evaluator_conflicts(db, req.id, eid)[1] for eid in panel_evaluators
        }
        for qt in submitted_quotes:
            non_conf_count = sum(
                1 for eid in panel_evaluators if qt.vendor_id not in conflicts_by_eval[eid]
            )
            if non_conf_count < 1:
                raise AppError(
                    status_code=409,
                    code="INSUFFICIENT_EVALUATORS",
                    message="Each submitted quotation requires at least 1 non-conflicted evaluator before recommending.",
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
    if prior_purchase is not None and payload.new_round:
        rejected_qids.discard(prior_purchase.quotation_id)

    eligible_quotes = [qt for qt in submitted_quotes if qt.id not in rejected_qids]
    top_score = max(qt.weighted_total for qt in eligible_quotes if qt.weighted_total is not None)

    if (
        q.weighted_total is not None
        and q.weighted_total < top_score
        and not payload.recommendation_reason
    ):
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

    policy_version, required_approvals, requires_senior = get_approval_requirement_for_amount(
        db, q.total_price
    )

    if prior_purchase is not None and payload.new_round:
        prior_purchase.approval_round += 1
        prior_purchase.recommended_by = officer.id
        prior_purchase.recommendation_reason = payload.recommendation_reason
        prior_purchase.amount = q.total_price
        prior_purchase.required_approvals = required_approvals
        prior_purchase.approval_policy_version = policy_version
        prior_purchase.requires_senior_finance = requires_senior
        prior_purchase.status = PurchaseStatus.PENDING_APPROVAL.value
        prior_purchase.decided_at = None
        purchase = prior_purchase
    else:
        max_round = (
            db.scalar(
                select(func.max(Purchase.approval_round)).where(
                    Purchase.requirement_id == req.id
                )
            )
            or 0
        )
        purchase = Purchase(
            requirement_id=req.id,
            quotation_id=q.id,
            recommended_by=officer.id,
            recommendation_reason=payload.recommendation_reason,
            amount=q.total_price,
            currency=req.currency,
            required_approvals=required_approvals,
            approval_policy_version=policy_version,
            approval_round=max_round + 1 if max_round else 1,
            requires_senior_finance=requires_senior,
            status=PurchaseStatus.PENDING_APPROVAL.value,
        )
        db.add(purchase)
    db.flush()

    from_status = req.status
    req.status = RequirementStatus.PENDING_APPROVAL.value

    # Notify eligible approvers (P2-17)
    eligible_approver_ids: list[int] = []
    candidate_ids = set(get_active_user_ids_for_role(db, UserRole.APPROVER.value)) | set(
        get_active_user_ids_for_role(db, UserRole.SENIOR_FINANCE_APPROVER.value)
    )
    for uid in candidate_ids:
        u = db.get(User, uid)
        if u is not None and u.approval_limit is not None and u.approval_limit >= purchase.amount:
            eligible_approver_ids.append(uid)
    if eligible_approver_ids:
        notify_users(
            db,
            user_ids=eligible_approver_ids,
            event_type="PURCHASE_PENDING_APPROVAL",
            title="Purchase waiting for approval",
            message=f"Purchase #{purchase.id} ({req.title}) for {purchase.currency} {purchase.amount} awaits approval.",
            entity_type="PURCHASE",
            entity_id=purchase.id,
        )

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
                "approval_policy_version": policy_version,
                "approval_round": purchase.approval_round,
                "requires_senior_finance": requires_senior,
                "from_status": from_status,
                "to_status": req.status,
            },
        )
    )
    db.commit()
    db.refresh(purchase)
    return _to_purchase_out(db, purchase)


# ---------------------------------------------------------------------------
# Purchases & Approvals (P2-9)
# ---------------------------------------------------------------------------
# ------------------------------------------------------------------ Used by routes: GET /api/v1/purchases (purchases.py) [READ]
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

    viewer_roles = get_user_role_names(db, viewer)
    is_approver_only = bool(
        viewer_roles & {UserRole.APPROVER.value, UserRole.SENIOR_FINANCE_APPROVER.value}
    ) and not bool(viewer_roles & {UserRole.ADMIN.value, UserRole.AUDITOR.value, UserRole.PROCUREMENT_OFFICER.value})

    if is_approver_only:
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


# ------------------------------------- Internal helper (_validate_approver_action) | Used by: approve_purchase, reject_purchase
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
        raise_sod_error("You cannot approve or reject a purchase you recommended.")

    req = db.get(Requirement, purchase.requirement_id)
    if req is not None and req.created_by == approver.id:
        raise_sod_error("A requirement owner cannot approve or reject its purchase.")

    is_panelist = db.scalar(
        select(RequirementEvaluator.id).where(
            RequirementEvaluator.requirement_id == purchase.requirement_id,
            RequirementEvaluator.evaluator_id == approver.id,
        )
    )
    if is_panelist is not None:
        raise_sod_error("An evaluator of a requirement cannot approve or reject its purchase.")

    if approver.approval_limit is None or purchase.amount > approver.approval_limit:
        raise AppError(
            status_code=403,
            code="LIMIT_EXCEEDED",
            message="Purchase amount exceeds your approval limit.",
        )

    existing = db.scalar(
        select(PurchaseApproval.id).where(
            PurchaseApproval.purchase_id == purchase.id,
            PurchaseApproval.approval_round == purchase.approval_round,
            PurchaseApproval.approver_id == approver.id,
        )
    )
    if existing is not None:
        raise AppError(
            status_code=409,
            code="DUPLICATE_APPROVAL",
            message="You have already recorded a decision on this purchase in the current round.",
        )
    return purchase


# ----------------------------------------- Used by routes: POST /api/v1/purchases/{purchase_id}/approve (purchases.py) [ACTION]
def approve_purchase(
    db: Session, approver: User, purchase_id: int, payload: ApprovalDecisionRequest
) -> PurchaseOut:
    locked_purchase = db.scalar(
        select(Purchase)
        .where(Purchase.id == purchase_id)
        .with_hint(Purchase, "WITH (UPDLOCK, ROWLOCK)", dialect_name="mssql")
        .with_for_update()
    )
    purchase = _validate_approver_action(db, locked_purchase, approver)
    req = db.get(Requirement, purchase.requirement_id)
    assert req is not None

    round_approvers = list(
        db.scalars(
            select(User)
            .join(PurchaseApproval, PurchaseApproval.approver_id == User.id)
            .where(
                PurchaseApproval.purchase_id == purchase.id,
                PurchaseApproval.approval_round == purchase.approval_round,
                PurchaseApproval.decision == ApprovalDecision.APPROVED.value,
            )
        ).all()
    )
    existing_approved_count = len(round_approvers)
    caller_is_senior = UserRole.SENIOR_FINANCE_APPROVER.value in get_user_role_names(
        db, approver
    )
    any_existing_senior = any(
        UserRole.SENIOR_FINANCE_APPROVER.value in get_user_role_names(db, u)
        for u in round_approvers
    )
    if (
        purchase.requires_senior_finance
        and not any_existing_senior
        and not caller_is_senior
        and (existing_approved_count + 1) >= purchase.required_approvals
    ):
        raise AppError(
            status_code=409,
            code="SENIOR_APPROVAL_REQUIRED",
            message="At least one approval must come from a Senior Finance Approver.",
        )

    db.add(
        PurchaseApproval(
            purchase_id=purchase.id,
            approval_round=purchase.approval_round,
            approver_id=approver.id,
            decision=ApprovalDecision.APPROVED.value,
            comment=payload.comment,
        )
    )
    db.flush()

    approved_count = existing_approved_count + 1
    from_status = purchase.status
    if approved_count >= purchase.required_approvals:
        purchase.status = PurchaseStatus.APPROVED.value
        purchase.decided_at = now_utc()
        req.status = RequirementStatus.APPROVED.value

    approver_label = approver.full_name or approver.email
    proc_recipients = sorted({req.created_by, purchase.recommended_by})
    fully_approved = purchase.status == PurchaseStatus.APPROVED.value
    notify_users(
        db,
        user_ids=proc_recipients,
        event_type="PURCHASE_APPROVED" if fully_approved else "PURCHASE_STEP_APPROVED",
        title="Purchase Approved — Ready for PO" if fully_approved else "Purchase Approval Recorded",
        message=(
            f"{approver_label} gave final approval for Purchase #{purchase.id} ({req.title}) ({approved_count}/{purchase.required_approvals}). Ready to issue PO."
            if fully_approved
            else f"{approver_label} approved Purchase #{purchase.id} ({req.title}) ({approved_count}/{purchase.required_approvals})."
        ),
        entity_type="PURCHASE",
        entity_id=purchase.id,
    )

    db.add(
        AuditLog(
            actor_id=approver.id,
            action="PURCHASE_APPROVED",
            entity_type="PURCHASE",
            entity_id=str(purchase.id),
            details={
                "approval_round": purchase.approval_round,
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


# ------------------------------------------ Used by routes: POST /api/v1/purchases/{purchase_id}/reject (purchases.py) [ACTION]
def reject_purchase(
    db: Session, approver: User, purchase_id: int, payload: ApprovalDecisionRequest
) -> PurchaseOut:
    locked_purchase = db.scalar(
        select(Purchase)
        .where(Purchase.id == purchase_id)
        .with_hint(Purchase, "WITH (UPDLOCK, ROWLOCK)", dialect_name="mssql")
        .with_for_update()
    )
    purchase = _validate_approver_action(db, locked_purchase, approver)
    req = db.get(Requirement, purchase.requirement_id)
    assert req is not None

    db.add(
        PurchaseApproval(
            purchase_id=purchase.id,
            approval_round=purchase.approval_round,
            approver_id=approver.id,
            decision=ApprovalDecision.REJECTED.value,
            comment=payload.comment,
        )
    )

    from_status = purchase.status
    purchase.status = PurchaseStatus.REJECTED.value
    purchase.decided_at = now_utc()
    req.status = RequirementStatus.UNDER_EVALUATION.value

    approver_label = approver.full_name or approver.email
    notify_users(
        db,
        user_ids=sorted({req.created_by, purchase.recommended_by}),
        event_type="PURCHASE_REJECTED",
        title="Purchase Recommendation Rejected",
        message=f"{approver_label} rejected Purchase #{purchase.id} ({req.title}): {payload.comment}",
        entity_type="PURCHASE",
        entity_id=purchase.id,
    )

    db.add(
        AuditLog(
            actor_id=approver.id,
            action="PURCHASE_REJECTED",
            entity_type="PURCHASE",
            entity_id=str(purchase.id),
            details={
                "approval_round": purchase.approval_round,
                "from_status": from_status,
                "to_status": purchase.status,
                "requirement_status": req.status,
            },
        )
    )
    db.commit()
    db.refresh(purchase)
    return _to_purchase_out(db, purchase)


# ------------------------- Used by routes: POST /api/v1/purchases/{purchase_id}/new-round (purchases.py) [ACTION]
def reopen_purchase_round(
    db: Session, officer: User, purchase_id: int
) -> PurchaseOut:
    purchase = db.get(Purchase, purchase_id)
    if purchase is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Purchase not found.")
    req = db.get(Requirement, purchase.requirement_id)
    if req is None or req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can start a new approval round.",
        )
    if purchase.status != PurchaseStatus.REJECTED.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Only REJECTED purchases can start a new round (current: {purchase.status}).",
        )
    if req.status != RequirementStatus.UNDER_EVALUATION.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Requirement must be in UNDER_EVALUATION (current: {req.status}).",
        )

    policy_version, required_approvals, requires_senior = get_approval_requirement_for_amount(
        db, purchase.amount
    )
    purchase.approval_round += 1
    purchase.approval_policy_version = policy_version
    purchase.required_approvals = required_approvals
    purchase.requires_senior_finance = requires_senior
    purchase.status = PurchaseStatus.PENDING_APPROVAL.value
    purchase.decided_at = None
    req.status = RequirementStatus.PENDING_APPROVAL.value

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="PURCHASE_NEW_ROUND_STARTED",
            entity_type="PURCHASE",
            entity_id=str(purchase.id),
            details={"approval_round": purchase.approval_round},
        )
    )
    db.commit()
    db.refresh(purchase)
    return _to_purchase_out(db, purchase)


# ---------------------------------------------------------------------------
# Purchase Orders (Issue & Read)
# ---------------------------------------------------------------------------
# ---------------------------------- Used by routes: POST /api/v1/purchases/{purchase_id}/purchase-order (purchases.py) [CREATE]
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

    vendor = db.get(Vendor, quotation.vendor_id)
    if vendor is None or vendor.status not in ELIGIBLE_VENDOR_STATUSES:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot issue PO to vendor in status {vendor.status if vendor else 'UNKNOWN'}.",
        )

    if payload.receiving_officer_id is not None:
        receiver = db.get(User, payload.receiving_officer_id)
        if (
            receiver is None
            or not receiver.is_active
            or UserRole.RECEIVING_OFFICER.value not in get_user_role_names(db, receiver)
        ):
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="receiving_officer_id must refer to an active RECEIVING_OFFICER user.",
            )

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
        status=PurchaseOrderStatus.ISSUED.value,
        receiving_officer_id=payload.receiving_officer_id,
        issued_by=officer.id,
        issued_at=now,
    )
    db.add(po)
    db.flush()

    q_items = list(
        db.scalars(
            select(QuotationItem)
            .where(QuotationItem.quotation_id == quotation.id)
            .order_by(QuotationItem.id.asc())
        ).all()
    )
    if q_items:
        for qi in q_items:
            ritem = db.get(RequirementItem, qi.requirement_item_id)
            db.add(
                PurchaseOrderItem(
                    purchase_order_id=po.id,
                    requirement_item_id=qi.requirement_item_id,
                    description=ritem.description if ritem else req.title,
                    unit_price=qi.unit_price,
                    ordered_qty=qi.quantity,
                    total_amount=qi.line_total,
                )
            )
    else:
        db.add(
            PurchaseOrderItem(
                purchase_order_id=po.id,
                requirement_item_id=None,
                description=req.title,
                unit_price=quotation.unit_price,
                ordered_qty=quotation.quantity,
                total_amount=quotation.total_price,
            )
        )
    db.flush()

    from_status = req.status
    req.status = RequirementStatus.ORDERED.value

    recipients = set(get_vendor_user_ids(db, quotation.vendor_id, owners_only=True))
    if po.receiving_officer_id is not None:
        recipients.add(po.receiving_officer_id)
    if recipients:
        notify_users(
            db,
            user_ids=sorted(recipients),
            event_type="PO_ISSUED",
            title="Purchase order issued",
            message=f"Purchase order {po.po_number} has been issued.",
            entity_type="PURCHASE_ORDER",
            entity_id=po.id,
        )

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
                "receiving_officer_id": po.receiving_officer_id,
                "from_status": from_status,
                "to_status": req.status,
            },
        )
    )
    db.commit()
    db.refresh(po)
    return _to_po_out(db, po)


# ------------------------------------------------------------ Used by routes: GET /api/v1/purchase-orders (purchases.py) [READ]
def list_purchase_orders(
    db: Session,
    viewer: User,
    *,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    stmt = select(PurchaseOrder)
    count_stmt = select(func.count()).select_from(PurchaseOrder)

    viewer_roles = get_user_role_names(db, viewer)
    if viewer_roles == {UserRole.VENDOR.value}:
        if not viewer.vendor_id:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        stmt = stmt.where(PurchaseOrder.vendor_id == viewer.vendor_id)
        count_stmt = count_stmt.where(PurchaseOrder.vendor_id == viewer.vendor_id)
    elif UserRole.RECEIVING_OFFICER.value in viewer_roles and not (
        viewer_roles
        & {UserRole.ADMIN.value, UserRole.AUDITOR.value, UserRole.PROCUREMENT_OFFICER.value}
    ):
        stmt = stmt.where(PurchaseOrder.receiving_officer_id == viewer.id)
        count_stmt = count_stmt.where(PurchaseOrder.receiving_officer_id == viewer.id)

    total = db.scalar(count_stmt) or 0
    rows = list(
        db.scalars(
            stmt.order_by(PurchaseOrder.issued_at.desc(), PurchaseOrder.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    hide_comment = UserRole.VENDOR.value in viewer_roles and len(viewer_roles) == 1
    return {
        "items": [_to_po_out(db, po, hide_officer_comment=hide_comment) for po in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


# ---------------------------------------------------- Used by routes: GET /api/v1/purchase-orders/{po_id} (purchases.py) [READ]
def get_purchase_order(db: Session, viewer: User, po_id: int) -> PurchaseOrderOut:
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Purchase order not found.")

    viewer_roles = get_user_role_names(db, viewer)
    if viewer_roles == {UserRole.VENDOR.value} and viewer.vendor_id != po.vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Purchase order not found.")
    if (
        UserRole.RECEIVING_OFFICER.value in viewer_roles
        and not (
            viewer_roles
            & {UserRole.ADMIN.value, UserRole.AUDITOR.value, UserRole.PROCUREMENT_OFFICER.value}
        )
        and po.receiving_officer_id != viewer.id
    ):
        raise AppError(status_code=404, code="NOT_FOUND", message="Purchase order not found.")

    hide_comment = UserRole.VENDOR.value in viewer_roles and len(viewer_roles) == 1
    return _to_po_out(db, po, hide_officer_comment=hide_comment)
