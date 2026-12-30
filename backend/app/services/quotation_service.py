from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.clock import now_utc
from app.core.exceptions import AppError
from app.core.jurisdiction import round_money
from app.core.rbac import get_user_role_names, resolve_vendor_context
from app.dbmodel.enums import (
    CriterionType,
    QuotationStatus,
    RequirementStatus,
    UserRole,
    VendorMemberRole,
    VendorStatus,
)
from app.dbmodel.models import (
    Category,
    ConflictDeclaration,
    EvaluationCriterion,
    Invitation,
    Purchase,
    Quotation,
    QuotationItem,
    QuotationScore,
    QuotationVersion,
    Requirement,
    RequirementEvaluator,
    RequirementItem,
    User,
    Vendor,
)
from app.schemas.quotation import (
    QuotationCreateRequest,
    QuotationItemInput,
    QuotationItemOut,
    QuotationItemPatchRequest,
    QuotationItemsReplaceRequest,
    QuotationOut,
    QuotationPatchRequest,
    QuotationReviseRequest,
    QuotationScoreOut,
    RequirementQuotationsResponse,
    SealedSubmissionStatusOut,
    VendorInvitationOut,
)
from app.schemas.requirement import RequirementDetailOut, RequirementItemOut
from app.schemas.vendor import VersionCompareOut, VersionDiffItemOut
from app.services.audit_helper import write_audit
from app.services.notification_service import notify_users
from app.services.requirement_service import REQUIREMENT_TRANSITIONS, _build_detail_out
from app.services.storage_service import (
    delete_document_best_effort,
    read_document_bytes,
    save_document,
    validate_upload_file,
)

OPEN_AFTER_CLOSE_STATUSES = {
    RequirementStatus.UNDER_EVALUATION.value,
    RequirementStatus.PENDING_APPROVAL.value,
    RequirementStatus.APPROVED.value,
    RequirementStatus.ORDERED.value,
}


ELIGIBLE_VENDOR_STATUSES = {
    VendorStatus.ACTIVE.value,
    VendorStatus.APPROVED.value,
}


# ------------------------ Internal helper (_quotation_items_out) | Used by: _build_quotation_snapshot, _to_quotation_out, update_quotation_item
def _quotation_items_out(db: Session, quotation_id: int) -> list[QuotationItemOut]:
    rows = db.execute(
        select(QuotationItem, RequirementItem)
        .join(RequirementItem, RequirementItem.id == QuotationItem.requirement_item_id)
        .where(QuotationItem.quotation_id == quotation_id)
        .order_by(RequirementItem.line_number.asc(), QuotationItem.id.asc())
    ).all()
    return [
        QuotationItemOut(
            id=qi.id,
            quotation_id=qi.quotation_id,
            requirement_item_id=qi.requirement_item_id,
            description=ri.description,
            unit_of_measure=ri.unit_of_measure,
            unit_price=qi.unit_price,
            quantity=qi.quantity,
            line_total=qi.line_total,
        )
        for qi, ri in rows
    ]


# --------------------------------------------- Internal helper (_build_quotation_snapshot) | Used by: _record_quotation_version
def _build_quotation_snapshot(db: Session, q: Quotation) -> dict[str, Any]:
    items = _quotation_items_out(db, q.id)
    return {
        "revision_number": q.revision_number,
        "parent_quotation_id": q.parent_quotation_id,
        "unit_price": str(q.unit_price),
        "quantity": q.quantity,
        "total_price": str(q.total_price),
        "lead_time_days": q.lead_time_days,
        "valid_until": q.valid_until.isoformat(),
        "technical_response": q.technical_response,
        "supporting_original_filename": q.supporting_original_filename,
        "status": q.status,
        "items": [
            {
                "requirement_item_id": i.requirement_item_id,
                "unit_price": str(i.unit_price),
                "quantity": i.quantity,
                "line_total": str(i.line_total),
            }
            for i in items
        ],
    }


# ------------------------ Internal helper (_record_quotation_version) | Used by: create_quotation_draft, revise_quotation, submit_quotation
def _record_quotation_version(
    db: Session, q: Quotation, changed_by: int, *, change_reason: str | None = None
) -> None:
    max_ver = (
        db.scalar(
            select(func.max(QuotationVersion.version_number)).where(
                QuotationVersion.quotation_id == q.id
            )
        )
        or 0
    )
    db.add(
        QuotationVersion(
            quotation_id=q.id,
            version_number=max_ver + 1,
            snapshot=_build_quotation_snapshot(db, q),
            change_reason=change_reason,
            changed_by=changed_by,
        )
    )


# ----------------------------------------------------------------------- Service helper | Used by: services/purchase_service.py
def _to_quotation_out(
    db: Session, q: Quotation, *, include_scores: bool = False
) -> QuotationOut:
    vendor = db.get(Vendor, q.vendor_id)
    items_out = _quotation_items_out(db, q.id)
    scores_out: list[QuotationScoreOut] = []
    if include_scores:
        rows = db.execute(
            select(QuotationScore, EvaluationCriterion)
            .join(EvaluationCriterion, EvaluationCriterion.id == QuotationScore.criterion_id)
            .where(QuotationScore.quotation_id == q.id)
            .order_by(EvaluationCriterion.id.asc())
        ).all()
        scores_out = [
            QuotationScoreOut(
                id=s.id,
                criterion_id=s.criterion_id,
                criterion_name=c.name,
                weight=c.weight,
                score=s.score,
                justification=s.justification,
                scored_by=s.scored_by,
                updated_at=s.updated_at,
            )
            for s, c in rows
        ]

    return QuotationOut(
        id=q.id,
        invitation_id=q.invitation_id,
        requirement_id=q.requirement_id,
        vendor_id=q.vendor_id,
        vendor_name=vendor.legal_name if vendor else None,
        unit_price=q.unit_price,
        quantity=q.quantity,
        total_price=q.total_price,
        lead_time_days=q.lead_time_days,
        valid_until=q.valid_until,
        technical_response=q.technical_response,
        supporting_original_filename=q.supporting_original_filename,
        revision_number=q.revision_number,
        parent_quotation_id=q.parent_quotation_id,
        status=q.status,
        price_score=q.price_score if include_scores else None,
        weighted_total=q.weighted_total if include_scores else None,
        items=items_out,
        scores=scores_out,
        submitted_at=q.submitted_at,
        superseded_at=q.superseded_at,
        created_at=q.created_at,
        updated_at=q.updated_at,
    )


# --------------------------------------- Service helper | Used by: quotation_service, purchase_service
def get_evaluator_conflicts(
    db: Session, requirement_id: int, evaluator_id: int
) -> tuple[bool, set[int]]:
    decls = list(
        db.scalars(
            select(ConflictDeclaration).where(
                ConflictDeclaration.requirement_id == requirement_id,
                ConflictDeclaration.evaluator_id == evaluator_id,
            )
        ).all()
    )
    if not decls:
        return False, set()
    conflicted: set[int] = set()
    for d in decls:
        conflicted.update(int(vid) for vid in (d.conflicted_vendor_ids or []))
    return True, conflicted


# --------------------------------------- Service helper | Used by: quotation_service
def _require_evaluator_quotation_access(
    db: Session, evaluator: User, q: Quotation
) -> None:
    assigned = db.scalar(
        select(RequirementEvaluator.id).where(
            RequirementEvaluator.requirement_id == q.requirement_id,
            RequirementEvaluator.evaluator_id == evaluator.id,
        )
    )
    if assigned is None:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="You are not assigned to the evaluation panel for this requirement.",
        )
    req = db.get(Requirement, q.requirement_id)
    if (
        req is None
        or req.status not in OPEN_AFTER_CLOSE_STATUSES
        or q.status != QuotationStatus.SUBMITTED.value
    ):
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")

    has_declared, conflicted_vendors = get_evaluator_conflicts(db, req.id, evaluator.id)
    if not has_declared:
        raise AppError(
            status_code=403,
            code="DECLARATION_REQUIRED",
            message="Submit a conflict-of-interest declaration before viewing quotations.",
        )
    if q.vendor_id in conflicted_vendors:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")


# ----------------------------------------------------------------------- Service helper | Used by: services/purchase_service.py
def recalculate_requirement_scores(db: Session, requirement_id: int) -> None:
    criteria = list(
        db.scalars(
            select(EvaluationCriterion).where(
                EvaluationCriterion.requirement_id == requirement_id
            )
        ).all()
    )
    submitted_quotes = list(
        db.scalars(
            select(Quotation).where(
                Quotation.requirement_id == requirement_id,
                Quotation.status == QuotationStatus.SUBMITTED.value,
            )
        ).all()
    )
    if not submitted_quotes:
        return

    panel_evaluators = list(
        db.scalars(
            select(RequirementEvaluator.evaluator_id).where(
                RequirementEvaluator.requirement_id == requirement_id
            )
        ).all()
    )
    panel_set = set(panel_evaluators)
    conflicts_by_eval = (
        {eid: get_evaluator_conflicts(db, requirement_id, eid)[1] for eid in panel_set}
        if panel_set
        else {}
    )

    lowest_total = min(q.total_price for q in submitted_quotes)
    price_criterion = next(
        (c for c in criteria if c.criterion_type == CriterionType.PRICE.value), None
    )
    manual_criteria = [
        c for c in criteria if c.criterion_type == CriterionType.MANUAL.value
    ]

    for q in submitted_quotes:
        q.price_score = round_money((Decimal(10) * lowest_total) / q.total_price)
        score_rows = list(
            db.scalars(
                select(QuotationScore).where(QuotationScore.quotation_id == q.id)
            ).all()
        )

        if panel_set:
            non_conflicted_evals = {
                eid
                for eid in panel_set
                if q.vendor_id not in conflicts_by_eval.get(eid, set())
            }
            scores_by_cid: dict[int, list[int]] = {}
            for s in score_rows:
                if s.scored_by in non_conflicted_evals:
                    scores_by_cid.setdefault(s.criterion_id, []).append(s.score)

            if price_criterion is not None and all(
                bool(scores_by_cid.get(mc.id)) for mc in manual_criteria
            ):
                weighted = (q.price_score / Decimal(10)) * Decimal(price_criterion.weight)
                for mc in manual_criteria:
                    vals = scores_by_cid[mc.id]
                    avg_score = round_money(
                        Decimal(sum(vals)) / Decimal(len(vals))
                    )
                    weighted += (avg_score / Decimal(10)) * Decimal(mc.weight)
                q.weighted_total = round_money(weighted)
            else:
                q.weighted_total = None
        else:
            scores_by_cid_single = {s.criterion_id: s.score for s in score_rows}
            if price_criterion is not None and all(
                mc.id in scores_by_cid_single for mc in manual_criteria
            ):
                weighted = (q.price_score / Decimal(10)) * Decimal(price_criterion.weight)
                for mc in manual_criteria:
                    weighted += (
                        Decimal(scores_by_cid_single[mc.id]) / Decimal(10)
                    ) * Decimal(mc.weight)
                q.weighted_total = round_money(weighted)
            else:
                q.weighted_total = None


# ------------------------ Internal helper (_ensure_req_items) | Used by: _apply_quotation_items, create_quotation_draft, update_quotation_draft
def _ensure_req_items(db: Session, req: Requirement) -> list[RequirementItem]:
    items = list(
        db.scalars(
            select(RequirementItem)
            .where(RequirementItem.requirement_id == req.id)
            .order_by(RequirementItem.line_number.asc(), RequirementItem.id.asc())
        ).all()
    )
    if (
        not items
        and req.quantity is not None
        and req.unit_of_measure is not None
        and req.estimated_unit_price is not None
    ):
        line_total = round_money(Decimal(req.quantity) * req.estimated_unit_price)
        row = RequirementItem(
            requirement_id=req.id,
            line_number=1,
            description=req.title[:300],
            quantity=req.quantity,
            unit_of_measure=req.unit_of_measure,
            estimated_unit_price=req.estimated_unit_price,
            estimated_total=line_total,
        )
        db.add(row)
        db.flush()
        items = [row]
    return items


# --------------------------- Internal helper (_apply_quotation_items) | Used by: create_quotation_draft, update_quotation_draft
def _apply_quotation_items(
    db: Session,
    req: Requirement,
    q: Quotation,
    items_in: list[QuotationItemInput],
) -> None:
    req_items = _ensure_req_items(db, req)
    req_items_by_id = {ri.id: ri for ri in req_items}
    errors: list[dict[str, str]] = []
    seen_ids: set[int] = set()

    for item in items_in:
        if item.requirement_item_id in seen_ids:
            errors.append(
                {
                    "field": "items",
                    "message": f"Duplicate requirement_item_id {item.requirement_item_id}.",
                }
            )
            continue
        seen_ids.add(item.requirement_item_id)
        ri = req_items_by_id.get(item.requirement_item_id)
        if ri is None:
            errors.append(
                {
                    "field": "items",
                    "message": f"Requirement item {item.requirement_item_id} does not belong to requirement {req.id}.",
                }
            )
        elif item.quantity != ri.quantity:
            errors.append(
                {
                    "field": "items",
                    "message": f"Quantity for item {ri.id} must equal {ri.quantity}.",
                }
            )

    if seen_ids != set(req_items_by_id.keys()):
        errors.append(
            {
                "field": "items",
                "message": "Quotation must include exactly one line per requirement item.",
            }
        )

    if errors:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Quotation line-item validation failed.",
            details=errors,
        )

    db.execute(delete(QuotationItem).where(QuotationItem.quotation_id == q.id))
    db.flush()

    total_price = Decimal(0)
    total_qty = 0
    for item in items_in:
        line_total = round_money(item.unit_price * item.quantity)
        db.add(
            QuotationItem(
                quotation_id=q.id,
                requirement_item_id=item.requirement_item_id,
                unit_price=item.unit_price,
                quantity=item.quantity,
                line_total=line_total,
            )
        )
        total_price += line_total
        total_qty += item.quantity

    total_price = round_money(total_price)
    q.quantity = total_qty
    q.total_price = total_price
    q.unit_price = round_money(total_price / Decimal(total_qty))
    db.flush()


# ------------------------ Internal helper (_validate_deadline_for_valid_until) | Used by: create_quotation_draft, update_quotation_draft
def _validate_deadline_for_valid_until(req: Requirement, valid_until: date) -> None:
    if req.quotation_deadline is not None:
        min_valid_until = req.quotation_deadline.date() + timedelta(days=30)
        if valid_until < min_valid_until:
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Quotation validation failed.",
                details=[
                    {
                        "field": "valid_until",
                        "message": "valid_until must be at least 30 days after the quotation deadline.",
                    }
                ],
            )


# ------------------------ Internal helper (_validate_quotation_terms) | Used by: create_quotation_draft, update_quotation_draft
def _validate_quotation_terms(
    req: Requirement, quantity: int, valid_until: date
) -> None:
    errors: list[dict[str, str]] = []
    if req.quantity is not None and quantity != req.quantity:
        errors.append(
            {
                "field": "quantity",
                "message": f"Quantity must equal requirement quantity ({req.quantity}).",
            }
        )
    if req.quotation_deadline is not None:
        min_valid_until = req.quotation_deadline.date() + timedelta(days=30)
        if valid_until < min_valid_until:
            errors.append(
                {
                    "field": "valid_until",
                    "message": "valid_until must be at least 30 days after the quotation deadline.",
                }
            )
    if errors:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Quotation validation failed.",
            details=errors,
        )


# ------------------------ Internal helper (_require_vendor_context) | Used by: create_quotation_draft, revise_quotation, submit_quotation
def _require_vendor_context(
    db: Session, vendor_user: User, *, require_owner: bool = False
) -> tuple[int, Vendor]:
    vendor_id, member_role = resolve_vendor_context(db, vendor_user)
    if not vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor profile not found.")
    if require_owner and member_role != VendorMemberRole.OWNER.value:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only a vendor OWNER can perform this action.",
        )
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor profile not found.")
    return vendor_id, vendor


# --------------------------------------------------------------- Used by routes: GET /api/v1/invitations (quotations.py) [READ]
def list_vendor_invitations(db: Session, vendor_user: User) -> list[VendorInvitationOut]:
    vendor_id, _ = resolve_vendor_context(db, vendor_user)
    if not vendor_id:
        return []

    rows = db.execute(
        select(Invitation, Requirement, Quotation, Category.name)
        .join(Requirement, Requirement.id == Invitation.requirement_id)
        .outerjoin(Category, Category.id == Requirement.category_id)
        .outerjoin(
            Quotation,
            (Quotation.invitation_id == Invitation.id)
            & (Quotation.status != QuotationStatus.SUPERSEDED.value),
        )
        .where(
            Invitation.vendor_id == vendor_id,
            Invitation.is_withdrawn == False,
            Requirement.status != RequirementStatus.DRAFT.value,
        )
        .order_by(Invitation.created_at.desc(), Invitation.id.desc())
    ).all()

    req_ids = [req.id for _, req, _, _ in rows]
    items_by_req: dict[int, list[RequirementItemOut]] = {}
    if req_ids:
        item_rows = db.scalars(
            select(RequirementItem)
            .where(RequirementItem.requirement_id.in_(req_ids))
            .order_by(RequirementItem.line_number.asc(), RequirementItem.id.asc())
        ).all()
        for it in item_rows:
            items_by_req.setdefault(it.requirement_id, []).append(
                RequirementItemOut.model_validate(it)
            )

    return [
        VendorInvitationOut(
            invitation_id=inv.id,
            requirement_id=req.id,
            requirement_title=req.title,
            requirement_status=req.status,
            category_name=cat_name,
            description=req.description,
            specifications=req.specifications,
            quantity=req.quantity,
            unit_of_measure=req.unit_of_measure,
            estimated_unit_price=req.estimated_unit_price,
            estimated_total=req.estimated_total,
            currency=req.currency,
            delivery_location=req.delivery_location,
            quotation_deadline=req.quotation_deadline,
            delivery_target=req.delivery_target,
            items=items_by_req.get(req.id, []),
            quotation_id=q.id if q else None,
            quotation_status=q.status if q else None,
        )
        for inv, req, q, cat_name in rows
    ]


# ---------------------------------- Used by routes: POST /api/v1/invitations/{invitation_id}/quotation (quotations.py) [CREATE]
def create_quotation_draft(
    db: Session, vendor_user: User, invitation_id: int, payload: QuotationCreateRequest
) -> QuotationOut:
    vendor_id, vendor = _require_vendor_context(db, vendor_user)
    if vendor.status not in ELIGIBLE_VENDOR_STATUSES:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Vendors in status {vendor.status} cannot create quotations.",
        )

    inv = db.get(Invitation, invitation_id)
    if inv is None or inv.vendor_id != vendor_id or inv.is_withdrawn:
        raise AppError(status_code=404, code="NOT_FOUND", message="Invitation not found.")

    req = db.get(Requirement, inv.requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    if req.status != RequirementStatus.PUBLISHED.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot create quotation when requirement is {req.status}.",
        )

    if req.quotation_deadline is None or now_utc() >= req.quotation_deadline:
        raise AppError(
            status_code=409,
            code="DEADLINE_PASSED",
            message="The quotation deadline has passed.",
        )

    existing = db.scalar(
        select(Quotation.id).where(
            Quotation.invitation_id == inv.id,
            Quotation.status != QuotationStatus.SUPERSEDED.value,
        )
    )
    if existing is not None:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="A quotation already exists for this invitation.",
        )

    if payload.items is not None:
        _validate_deadline_for_valid_until(req, payload.valid_until)
        q = Quotation(
            invitation_id=inv.id,
            requirement_id=req.id,
            vendor_id=vendor_id,
            revision_number=1,
            unit_price=Decimal("1.00"),
            quantity=1,
            total_price=Decimal("1.00"),
            lead_time_days=payload.lead_time_days,
            valid_until=payload.valid_until,
            technical_response=payload.technical_response,
            status=QuotationStatus.DRAFT.value,
        )
        db.add(q)
        db.flush()
        _apply_quotation_items(db, req, q, payload.items)
    else:
        assert payload.unit_price is not None and payload.quantity is not None
        _validate_quotation_terms(req, payload.quantity, payload.valid_until)
        total_price = round_money(payload.unit_price * payload.quantity)
        q = Quotation(
            invitation_id=inv.id,
            requirement_id=req.id,
            vendor_id=vendor_id,
            revision_number=1,
            unit_price=payload.unit_price,
            quantity=payload.quantity,
            total_price=total_price,
            lead_time_days=payload.lead_time_days,
            valid_until=payload.valid_until,
            technical_response=payload.technical_response,
            status=QuotationStatus.DRAFT.value,
        )
        db.add(q)
        db.flush()
        req_items = _ensure_req_items(db, req)
        if len(req_items) == 1:
            _apply_quotation_items(
                db,
                req,
                q,
                [
                    QuotationItemInput(
                        requirement_item_id=req_items[0].id,
                        unit_price=payload.unit_price,
                        quantity=payload.quantity,
                    )
                ],
            )

    _record_quotation_version(db, q, vendor_user.id)
    db.commit()
    db.refresh(q)
    return _to_quotation_out(db, q)


# ------------------------------------------------- Used by routes: GET /api/v1/quotations/{quotation_id} (quotations.py) [READ]
def get_quotation(db: Session, viewer: User, quotation_id: int) -> QuotationOut:
    q = db.get(Quotation, quotation_id)
    if q is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")

    viewer_roles = get_user_role_names(db, viewer)
    if viewer_roles == {UserRole.VENDOR.value}:
        own_vid, _ = resolve_vendor_context(db, viewer)
        if not own_vid or q.vendor_id != own_vid:
            raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")
    elif UserRole.AUDITOR.value in viewer_roles:
        return _to_quotation_out(db, q, include_scores=True)
    elif UserRole.PROCUREMENT_OFFICER.value in viewer_roles:
        req = db.get(Requirement, q.requirement_id)
        if (
            req is None
            or req.created_by != viewer.id
            or req.status == RequirementStatus.PUBLISHED.value
            or req.status == RequirementStatus.DRAFT.value
            or q.status != QuotationStatus.SUBMITTED.value
        ):
            raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")
    elif UserRole.EVALUATOR.value in viewer_roles:
        _require_evaluator_quotation_access(db, viewer, q)
        return _to_quotation_out(db, q, include_scores=True)
    elif viewer_roles <= {UserRole.APPROVER.value, UserRole.SENIOR_FINANCE_APPROVER.value}:
        purchase_stmt = select(Purchase.id).where(Purchase.quotation_id == q.id)
        if viewer.approval_limit is not None:
            purchase_stmt = purchase_stmt.where(Purchase.amount <= viewer.approval_limit)
        if db.scalar(purchase_stmt) is None:
            raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")

    return _to_quotation_out(db, q)


# --------------------------------------------- Used by routes: PATCH /api/v1/quotations/{quotation_id} (quotations.py) [UPDATE]
def update_quotation_draft(
    db: Session, vendor_user: User, quotation_id: int, payload: QuotationPatchRequest
) -> QuotationOut:
    vendor_id, vendor = _require_vendor_context(db, vendor_user)
    if vendor.status not in ELIGIBLE_VENDOR_STATUSES:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Vendors in status {vendor.status} cannot update quotations.",
        )

    q = db.get(Quotation, quotation_id)
    if q is None or q.vendor_id != vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")

    if q.status != QuotationStatus.DRAFT.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Submitted or superseded quotations are locked and cannot be edited.",
        )

    req = db.get(Requirement, q.requirement_id)
    if req is None or req.status != RequirementStatus.PUBLISHED.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Quotation cannot be edited because the requirement is not open.",
        )

    if req.quotation_deadline is None or now_utc() >= req.quotation_deadline:
        raise AppError(
            status_code=409,
            code="DEADLINE_PASSED",
            message="The quotation deadline has passed.",
        )

    for field in payload.model_fields_set - {"items", "change_reason", "unit_price", "quantity"}:
        setattr(q, field, getattr(payload, field))

    if payload.items is not None:
        _validate_deadline_for_valid_until(req, q.valid_until)
        _apply_quotation_items(db, req, q, payload.items)
    else:
        new_unit_price = payload.unit_price if payload.unit_price is not None else q.unit_price
        new_quantity = payload.quantity if payload.quantity is not None else q.quantity
        _validate_quotation_terms(req, new_quantity, q.valid_until)
        q.unit_price = new_unit_price
        q.quantity = new_quantity
        q.total_price = round_money(new_unit_price * new_quantity)
        req_items = _ensure_req_items(db, req)
        if len(req_items) == 1 and (
            payload.unit_price is not None or payload.quantity is not None
        ):
            _apply_quotation_items(
                db,
                req,
                q,
                [
                    QuotationItemInput(
                        requirement_item_id=req_items[0].id,
                        unit_price=new_unit_price,
                        quantity=new_quantity,
                    )
                ],
            )

    _record_quotation_version(db, q, vendor_user.id, change_reason=payload.change_reason)
    db.commit()
    db.refresh(q)
    return _to_quotation_out(db, q)


# ------------------------------------------- Used by routes: GET /api/v1/quotations/{quotation_id}/items (quotations.py) [READ]
def list_quotation_items(
    db: Session, viewer: User, quotation_id: int
) -> list[QuotationItemOut]:
    detail = get_quotation(db, viewer, quotation_id)
    return detail.items


# ----------------------------------------- Used by routes: PUT /api/v1/quotations/{quotation_id}/items (quotations.py) [UPDATE]
def replace_quotation_items(
    db: Session, vendor_user: User, quotation_id: int, payload: QuotationItemsReplaceRequest
) -> list[QuotationItemOut]:
    q = update_quotation_draft(
        db,
        vendor_user,
        quotation_id,
        QuotationPatchRequest(items=payload.items, change_reason=payload.change_reason),
    )
    return q.items


# ----------------------------- Used by routes: PATCH /api/v1/quotations/{quotation_id}/items/{item_id} (quotations.py) [UPDATE]
def update_quotation_item(
    db: Session,
    vendor_user: User,
    quotation_id: int,
    item_id: int,
    payload: QuotationItemPatchRequest,
) -> QuotationItemOut:
    vendor_id, vendor = _require_vendor_context(db, vendor_user)
    if vendor.status not in ELIGIBLE_VENDOR_STATUSES:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Vendors in status {vendor.status} cannot update quotations.",
        )

    q = db.get(Quotation, quotation_id)
    if q is None or q.vendor_id != vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")
    if q.status != QuotationStatus.DRAFT.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Submitted or superseded quotations are locked.",
        )

    req = db.get(Requirement, q.requirement_id)
    if req is None or req.status != RequirementStatus.PUBLISHED.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Requirement is not open for quotation edits.",
        )
    if req.quotation_deadline is None or now_utc() >= req.quotation_deadline:
        raise AppError(
            status_code=409,
            code="DEADLINE_PASSED",
            message="The quotation deadline has passed.",
        )

    qi = db.scalar(
        select(QuotationItem).where(
            QuotationItem.id == item_id,
            QuotationItem.quotation_id == q.id,
        )
    )
    if qi is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation item not found.")

    ri = db.get(RequirementItem, qi.requirement_item_id)
    if payload.quantity is not None and ri is not None and payload.quantity != ri.quantity:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Quotation line-item validation failed.",
            details=[
                {
                    "field": "quantity",
                    "message": f"Quantity for item {ri.id} must equal {ri.quantity}.",
                }
            ],
        )

    if payload.unit_price is not None:
        qi.unit_price = payload.unit_price
    if payload.quantity is not None:
        qi.quantity = payload.quantity
    qi.line_total = round_money(qi.unit_price * qi.quantity)
    db.flush()

    all_items = list(
        db.scalars(select(QuotationItem).where(QuotationItem.quotation_id == q.id)).all()
    )
    q.quantity = sum(i.quantity for i in all_items)
    q.total_price = round_money(sum((i.line_total for i in all_items), Decimal(0)))
    q.unit_price = round_money(q.total_price / Decimal(q.quantity))
    _record_quotation_version(db, q, vendor_user.id, change_reason=payload.change_reason)
    db.commit()
    return next(i for i in _quotation_items_out(db, q.id) if i.id == qi.id)


# ----------------------------------------- Used by routes: POST /api/v1/quotations/{quotation_id}/file (quotations.py) [CREATE]
def upload_quotation_supporting_file(
    db: Session,
    vendor_user: User,
    quotation_id: int,
    original_filename: str,
    content: bytes,
) -> QuotationOut:
    vendor_id, _ = _require_vendor_context(db, vendor_user)
    q = db.get(Quotation, quotation_id)
    if q is None or q.vendor_id != vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")

    if q.status != QuotationStatus.DRAFT.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Submitted quotations are locked.",
        )

    req = db.get(Requirement, q.requirement_id)
    if req is None or req.status != RequirementStatus.PUBLISHED.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Requirement is not open for quotations.",
        )
    if req.quotation_deadline is None or now_utc() >= req.quotation_deadline:
        raise AppError(
            status_code=409,
            code="DEADLINE_PASSED",
            message="The quotation deadline has passed.",
        )

    ext, content_type = validate_upload_file(original_filename, content)
    stored_ref = save_document(ext, content, subfolder="quotations")  

    try:
        q.supporting_original_filename = Path(original_filename).name[:255]
        q.supporting_stored_filename = stored_ref
        q.supporting_content_type = content_type
        q.supporting_file_size = len(content)
        _record_quotation_version(db, q, vendor_user.id, change_reason="Uploaded supporting file")
        db.commit()
        db.refresh(q)
        return _to_quotation_out(db, q)
    except Exception:
        db.rollback()
        delete_document_best_effort(stored_ref)
        raise


# ----------------------------------- Used by routes: GET /api/v1/quotations/{quotation_id}/file/download (quotations.py) [READ]
def get_quotation_file_for_download(
    db: Session, viewer: User, quotation_id: int
) -> tuple[Quotation, bytes]:
    q = db.get(Quotation, quotation_id)
    if q is None or not q.supporting_stored_filename:
        raise AppError(status_code=404, code="NOT_FOUND", message="Supporting file not found.")

    viewer_roles = get_user_role_names(db, viewer)
    if viewer_roles == {UserRole.VENDOR.value}:
        own_vid, _ = resolve_vendor_context(db, viewer)
        if not own_vid or q.vendor_id != own_vid:
            raise AppError(status_code=404, code="NOT_FOUND", message="Supporting file not found.")
    elif UserRole.AUDITOR.value in viewer_roles:
        pass
    elif UserRole.PROCUREMENT_OFFICER.value in viewer_roles:
        req = db.get(Requirement, q.requirement_id)
        if (
            req is None
            or req.created_by != viewer.id
            or req.status in {RequirementStatus.DRAFT.value, RequirementStatus.PUBLISHED.value}
            or q.status != QuotationStatus.SUBMITTED.value
        ):
            raise AppError(status_code=404, code="NOT_FOUND", message="Supporting file not found.")
    elif UserRole.EVALUATOR.value in viewer_roles:
        _require_evaluator_quotation_access(db, viewer, q)
    elif viewer_roles <= {UserRole.APPROVER.value, UserRole.SENIOR_FINANCE_APPROVER.value}:
        purchase_stmt = select(Purchase.id).where(Purchase.quotation_id == q.id)
        if viewer.approval_limit is not None:
            purchase_stmt = purchase_stmt.where(Purchase.amount <= viewer.approval_limit)
        if db.scalar(purchase_stmt) is None:
            raise AppError(status_code=404, code="NOT_FOUND", message="Supporting file not found.")

    content = read_document_bytes(q.supporting_stored_filename)
    return q, content


# --------------------------------------- Used by routes: POST /api/v1/quotations/{quotation_id}/submit (quotations.py) [ACTION]
def submit_quotation(
    db: Session, vendor_user: User, quotation_id: int
) -> QuotationOut:
    vendor_id, vendor = _require_vendor_context(db, vendor_user, require_owner=True)
    if vendor.status not in ELIGIBLE_VENDOR_STATUSES:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Vendors in status {vendor.status} cannot submit quotations.",
        )

    q = db.get(Quotation, quotation_id)
    if q is None or q.vendor_id != vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")

    if q.status != QuotationStatus.DRAFT.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Quotation has already been submitted or superseded.",
        )

    req = db.get(Requirement, q.requirement_id)
    if req is None or req.status != RequirementStatus.PUBLISHED.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Requirement is not open for quotation submission.",
        )

    now = now_utc()
    if req.quotation_deadline is None or now >= req.quotation_deadline:
        raise AppError(
            status_code=409,
            code="DEADLINE_PASSED",
            message="The quotation deadline has passed.",
        )

    q.status = QuotationStatus.SUBMITTED.value
    q.submitted_at = now
    _record_quotation_version(db, q, vendor_user.id, change_reason="Submitted quotation")
    notify_users(
        db,
        user_ids=[req.created_by],
        event_type="QUOTATION_SUBMITTED",
        title="Sealed Quotation Submitted",
        message=f"{vendor.legal_name} submitted a sealed quotation for '{req.title}' (Rev #{q.revision_number}).",
        entity_type="REQUIREMENT",
        entity_id=req.id,
    )
    write_audit(
        db,
        actor_id=vendor_user.id,
        action="QUOTATION_SUBMITTED",
        entity_type="QUOTATION",
        entity_id=q.id,
        details={
            "requirement_id": req.id,
            "revision_number": q.revision_number,
            "from_status": "DRAFT",
            "to_status": "SUBMITTED",
        },
    )
    db.commit()
    db.refresh(q)
    return _to_quotation_out(db, q)


# --------------------------------------- Used by routes: POST /api/v1/quotations/{quotation_id}/revise (quotations.py) [CREATE]
def revise_quotation(
    db: Session,
    vendor_user: User,
    quotation_id: int,
    payload: QuotationReviseRequest | None = None,
) -> QuotationOut:
    vendor_id, vendor = _require_vendor_context(db, vendor_user, require_owner=True)
    if vendor.status not in ELIGIBLE_VENDOR_STATUSES:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Vendors in status {vendor.status} cannot revise quotations.",
        )

    q = db.get(Quotation, quotation_id)
    if q is None or q.vendor_id != vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")

    if q.status != QuotationStatus.SUBMITTED.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Only SUBMITTED quotations can be revised.",
        )

    req = db.get(Requirement, q.requirement_id)
    if req is None or req.status != RequirementStatus.PUBLISHED.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Quotation can only be revised while the requirement is PUBLISHED.",
        )

    now = now_utc()
    if req.quotation_deadline is None or now >= req.quotation_deadline:
        raise AppError(
            status_code=409,
            code="DEADLINE_PASSED",
            message="The quotation deadline has passed.",
        )

    # Mark previous revision SUPERSEDED before creating active DRAFT (respects uq_quotations_active_invitation)
    old_items = list(
        db.scalars(select(QuotationItem).where(QuotationItem.quotation_id == q.id)).all()
    )
    q.status = QuotationStatus.SUPERSEDED.value
    q.superseded_at = now
    db.flush()

    new_q = Quotation(
        invitation_id=q.invitation_id,
        requirement_id=q.requirement_id,
        vendor_id=q.vendor_id,
        revision_number=q.revision_number + 1,
        parent_quotation_id=q.id,
        unit_price=q.unit_price,
        quantity=q.quantity,
        total_price=q.total_price,
        lead_time_days=q.lead_time_days,
        valid_until=q.valid_until,
        technical_response=q.technical_response,
        supporting_original_filename=q.supporting_original_filename,
        supporting_stored_filename=q.supporting_stored_filename,
        supporting_content_type=q.supporting_content_type,
        supporting_file_size=q.supporting_file_size,
        status=QuotationStatus.DRAFT.value,
    )
    db.add(new_q)
    db.flush()

    for oi in old_items:
        db.add(
            QuotationItem(
                quotation_id=new_q.id,
                requirement_item_id=oi.requirement_item_id,
                unit_price=oi.unit_price,
                quantity=oi.quantity,
                line_total=oi.line_total,
            )
        )
    db.flush()

    reason = payload.change_reason if payload else None
    _record_quotation_version(
        db,
        new_q,
        vendor_user.id,
        change_reason=reason or f"Revision {new_q.revision_number} from quotation #{q.id}",
    )
    write_audit(
        db,
        actor_id=vendor_user.id,
        action="QUOTATION_REVISED",
        entity_type="QUOTATION",
        entity_id=new_q.id,
        details={
            "parent_quotation_id": q.id,
            "revision_number": new_q.revision_number,
            "superseded_quotation_id": q.id,
        },
    )
    db.commit()
    db.refresh(new_q)
    return _to_quotation_out(db, new_q)


# ---------------------------------------- Used by routes: GET /api/v1/quotations/{quotation_id}/versions (quotations.py) [READ]
def list_quotation_versions(
    db: Session, viewer: User, quotation_id: int
) -> list[QuotationVersion]:
    get_quotation(db, viewer, quotation_id)
    return list(
        db.scalars(
            select(QuotationVersion)
            .where(QuotationVersion.quotation_id == quotation_id)
            .order_by(QuotationVersion.version_number.desc())
        ).all()
    )


# -------------------------------- Used by routes: GET /api/v1/quotations/{quotation_id}/versions/compare (quotations.py) [READ]
def compare_quotation_versions(
    db: Session, viewer: User, quotation_id: int, from_version: int, to_version: int
) -> VersionCompareOut:
    get_quotation(db, viewer, quotation_id)
    v_from = db.scalar(
        select(QuotationVersion).where(
            QuotationVersion.quotation_id == quotation_id,
            QuotationVersion.version_number == from_version,
        )
    )
    v_to = db.scalar(
        select(QuotationVersion).where(
            QuotationVersion.quotation_id == quotation_id,
            QuotationVersion.version_number == to_version,
        )
    )
    if v_from is None or v_to is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation version not found.")

    keys = sorted(set(v_from.snapshot.keys()) | set(v_to.snapshot.keys()))
    diffs = [
        VersionDiffItemOut(
            field=k,
            old=v_from.snapshot.get(k),
            new=v_to.snapshot.get(k),
        )
        for k in keys
        if v_from.snapshot.get(k) != v_to.snapshot.get(k)
    ]
    return VersionCompareOut(
        entity_type="QUOTATION",
        entity_id=quotation_id,
        from_version=from_version,
        to_version=to_version,
        differences=diffs,
    )


# ---------------------------------- Used by routes: GET /api/v1/requirements/{requirement_id}/quotations (quotations.py) [READ]
def list_requirement_quotations(
    db: Session, viewer: User, requirement_id: int
) -> RequirementQuotationsResponse:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    viewer_roles = get_user_role_names(db, viewer)
    is_auditor = UserRole.AUDITOR.value in viewer_roles
    is_owner = req.created_by == viewer.id
    is_evaluator = UserRole.EVALUATOR.value in viewer_roles and not is_owner and not is_auditor

    if is_evaluator:
        assigned = db.scalar(
            select(RequirementEvaluator.id).where(
                RequirementEvaluator.requirement_id == req.id,
                RequirementEvaluator.evaluator_id == viewer.id,
            )
        )
        if assigned is None:
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="You are not assigned to the evaluation panel for this requirement.",
            )
        if req.status not in OPEN_AFTER_CLOSE_STATUSES:
            return RequirementQuotationsResponse(sealed=True, submissions=[], quotations=[])
        has_declared, conflicted_vendors = get_evaluator_conflicts(db, req.id, viewer.id)
        if not has_declared:
            raise AppError(
                status_code=403,
                code="DECLARATION_REQUIRED",
                message="Submit a conflict-of-interest declaration before viewing quotations.",
            )
        quotes = list(
            db.scalars(
                select(Quotation)
                .where(
                    Quotation.requirement_id == req.id,
                    Quotation.status == QuotationStatus.SUBMITTED.value,
                )
                .order_by(Quotation.submitted_at.asc(), Quotation.id.asc())
            ).all()
        )
        visible_quotes = [q for q in quotes if q.vendor_id not in conflicted_vendors]
        return RequirementQuotationsResponse(
            sealed=False,
            submissions=[],
            quotations=[_to_quotation_out(db, q, include_scores=True) for q in visible_quotes],
        )

    if not is_auditor and not is_owner:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can view quotations.",
        )

    # Sealed rule (§5.5): before close, show ONLY whether invited vendors have submitted (non-superseded)
    if req.status == RequirementStatus.PUBLISHED.value and not is_auditor:
        rows = db.execute(
            select(Invitation, Vendor.legal_name, Quotation)
            .join(Vendor, Vendor.id == Invitation.vendor_id)
            .outerjoin(
                Quotation,
                (Quotation.invitation_id == Invitation.id)
                & (Quotation.status != QuotationStatus.SUPERSEDED.value),
            )
            .where(Invitation.requirement_id == req.id)
            .order_by(Invitation.id.asc())
        ).all()
        submissions = [
            SealedSubmissionStatusOut(
                invitation_id=inv.id,
                vendor_id=inv.vendor_id,
                vendor_name=legal_name,
                submitted=bool(q and q.status == QuotationStatus.SUBMITTED.value),
                submitted_at=q.submitted_at if (q and q.status == QuotationStatus.SUBMITTED.value) else None,
            )
            for inv, legal_name, q in rows
        ]
        return RequirementQuotationsResponse(sealed=True, submissions=submissions, quotations=[])

    if is_auditor:
        quotes = list(
            db.scalars(
                select(Quotation)
                .where(Quotation.requirement_id == req.id)
                .order_by(Quotation.invitation_id.asc(), Quotation.revision_number.asc())
            ).all()
        )
        return RequirementQuotationsResponse(
            sealed=False,
            submissions=[],
            quotations=[_to_quotation_out(db, q, include_scores=True) for q in quotes],
        )

    if req.status in OPEN_AFTER_CLOSE_STATUSES:
        quotes = list(
            db.scalars(
                select(Quotation)
                .where(
                    Quotation.requirement_id == req.id,
                    Quotation.status == QuotationStatus.SUBMITTED.value,
                )
                .order_by(Quotation.submitted_at.asc(), Quotation.id.asc())
            ).all()
        )
        return RequirementQuotationsResponse(
            sealed=False,
            submissions=[],
            quotations=[_to_quotation_out(db, q, include_scores=True) for q in quotes],
        )

    return RequirementQuotationsResponse(sealed=False, submissions=[], quotations=[])


# ------------------------- Used by routes: POST /api/v1/requirements/{requirement_id}/close-quotations (quotations.py) [ACTION]
def close_quotations(
    db: Session, officer: User, requirement_id: int
) -> RequirementDetailOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    if req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can close quotations.",
        )

    target_status = REQUIREMENT_TRANSITIONS.get((req.status, "close-quotations"))
    if target_status is None:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot close quotations from status {req.status}.",
        )

    now = now_utc()

    submitted_count = db.scalar(
        select(func.count())
        .select_from(Quotation)
        .where(
            Quotation.requirement_id == req.id,
            Quotation.status == QuotationStatus.SUBMITTED.value,
        )
    ) or 0
    if submitted_count < 1:
        raise AppError(
            status_code=409,
            code="NO_QUOTATIONS",
            message="At least one submitted quotation is required before closing.",
        )

    from_status = req.status
    req.status = target_status
    req.closed_at = now
    recalculate_requirement_scores(db, req.id)
    panel_ids = list(
        db.scalars(
            select(RequirementEvaluator.evaluator_id).where(
                RequirementEvaluator.requirement_id == req.id
            )
        ).all()
    )
    if panel_ids:
        notify_users(
            db,
            user_ids=panel_ids,
            event_type="EVALUATION_OPEN",
            title="Evaluation open",
            message=f"Quotations closed for '{req.title}'. Submit your conflict declaration and scores.",
            entity_type="REQUIREMENT",
            entity_id=req.id,
        )
    write_audit(
        db,
        actor_id=officer.id,
        action="QUOTATIONS_CLOSED",
        entity_type="REQUIREMENT",
        entity_id=req.id,
        details={
            "from_status": from_status,
            "to_status": target_status,
            "submitted_count": submitted_count,
        },
    )
    db.commit()
    db.refresh(req)
    return _build_detail_out(db, req, officer)
