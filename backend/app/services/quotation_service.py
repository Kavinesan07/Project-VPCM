from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from app.core.clock import now_utc
from app.core.exceptions import AppError
from app.core.jurisdiction import round_money
from app.dbmodel.enums import (
    CriterionType,
    QuotationStatus,
    RequirementStatus,
    UserRole,
)
from app.dbmodel.models import (
    AuditLog,
    EvaluationCriterion,
    Invitation,
    Purchase,
    Quotation,
    QuotationScore,
    Requirement,
    User,
    Vendor,
)
from app.schemas.quotation import (
    QuotationCreateRequest,
    QuotationOut,
    QuotationPatchRequest,
    QuotationScoreOut,
    RequirementQuotationsResponse,
    SealedSubmissionStatusOut,
    VendorInvitationOut,
)
from app.schemas.requirement import RequirementDetailOut
from app.services.requirement_service import REQUIREMENT_TRANSITIONS, _build_detail_out
from app.services.storage_service import (
    delete_document_best_effort,
    read_document_bytes,
    save_document,
    validate_upload_file,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

OPEN_AFTER_CLOSE_STATUSES = {
    RequirementStatus.UNDER_EVALUATION.value,
    RequirementStatus.PENDING_APPROVAL.value,
    RequirementStatus.APPROVED.value,
    RequirementStatus.ORDERED.value,
}


def _to_quotation_out(
    db: Session, q: Quotation, *, include_scores: bool = False
) -> QuotationOut:
    vendor = db.get(Vendor, q.vendor_id)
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
        status=q.status,
        price_score=q.price_score if include_scores else None,
        weighted_total=q.weighted_total if include_scores else None,
        scores=scores_out,
        submitted_at=q.submitted_at,
        created_at=q.created_at,
        updated_at=q.updated_at,
    )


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
        scores_by_cid = {s.criterion_id: s.score for s in score_rows}

        if price_criterion is not None and all(
            mc.id in scores_by_cid for mc in manual_criteria
        ):
            weighted = (q.price_score / Decimal(10)) * Decimal(price_criterion.weight)
            for mc in manual_criteria:
                weighted += (Decimal(scores_by_cid[mc.id]) / Decimal(10)) * Decimal(
                    mc.weight
                )
            q.weighted_total = round_money(weighted)
        else:
            q.weighted_total = None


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


def list_vendor_invitations(db: Session, vendor_user: User) -> list[VendorInvitationOut]:
    if not vendor_user.vendor_id:
        return []

    rows = db.execute(
        select(Invitation, Requirement, Quotation)
        .join(Requirement, Requirement.id == Invitation.requirement_id)
        .outerjoin(Quotation, Quotation.invitation_id == Invitation.id)
        .where(
            Invitation.vendor_id == vendor_user.vendor_id,
            Requirement.status != RequirementStatus.DRAFT.value,
        )
        .order_by(Invitation.created_at.desc(), Invitation.id.desc())
    ).all()

    return [
        VendorInvitationOut(
            invitation_id=inv.id,
            requirement_id=req.id,
            requirement_title=req.title,
            requirement_status=req.status,
            quantity=req.quantity,
            unit_of_measure=req.unit_of_measure,
            currency=req.currency,
            delivery_location=req.delivery_location,
            quotation_deadline=req.quotation_deadline,
            delivery_target=req.delivery_target,
            quotation_id=q.id if q else None,
            quotation_status=q.status if q else None,
        )
        for inv, req, q in rows
    ]


def create_quotation_draft(
    db: Session, vendor_user: User, invitation_id: int, payload: QuotationCreateRequest
) -> QuotationOut:
    inv = db.get(Invitation, invitation_id)
    if inv is None or not vendor_user.vendor_id or inv.vendor_id != vendor_user.vendor_id:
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

    existing = db.scalar(select(Quotation.id).where(Quotation.invitation_id == inv.id))
    if existing is not None:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="A quotation already exists for this invitation.",
        )

    _validate_quotation_terms(req, payload.quantity, payload.valid_until)
    total_price = round_money(payload.unit_price * payload.quantity)

    q = Quotation(
        invitation_id=inv.id,
        requirement_id=req.id,
        vendor_id=vendor_user.vendor_id,
        unit_price=payload.unit_price,
        quantity=payload.quantity,
        total_price=total_price,
        lead_time_days=payload.lead_time_days,
        valid_until=payload.valid_until,
        technical_response=payload.technical_response,
        status=QuotationStatus.DRAFT.value,
    )
    db.add(q)
    db.commit()
    db.refresh(q)
    return _to_quotation_out(db, q)


def get_quotation(db: Session, viewer: User, quotation_id: int) -> QuotationOut:
    q = db.get(Quotation, quotation_id)
    if q is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")

    if viewer.role == UserRole.VENDOR.value:
        if not viewer.vendor_id or q.vendor_id != viewer.vendor_id:
            raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")
    elif viewer.role == UserRole.PROCUREMENT_OFFICER.value:
        req = db.get(Requirement, q.requirement_id)
        if (
            req is None
            or req.created_by != viewer.id
            or req.status == RequirementStatus.PUBLISHED.value
            or req.status == RequirementStatus.DRAFT.value
            or q.status != QuotationStatus.SUBMITTED.value
        ):
            raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")
    elif viewer.role == UserRole.APPROVER.value:
        purchase_stmt = select(Purchase.id).where(Purchase.quotation_id == q.id)
        if viewer.approval_limit is not None:
            purchase_stmt = purchase_stmt.where(Purchase.amount <= viewer.approval_limit)
        if db.scalar(purchase_stmt) is None:
            raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")

    return _to_quotation_out(db, q)


def update_quotation_draft(
    db: Session, vendor_user: User, quotation_id: int, payload: QuotationPatchRequest
) -> QuotationOut:
    q = db.get(Quotation, quotation_id)
    if q is None or not vendor_user.vendor_id or q.vendor_id != vendor_user.vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")

    if q.status != QuotationStatus.DRAFT.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Submitted quotations are locked and cannot be edited.",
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

    new_unit_price = payload.unit_price if payload.unit_price is not None else q.unit_price
    new_quantity = payload.quantity if payload.quantity is not None else q.quantity
    new_valid_until = payload.valid_until if payload.valid_until is not None else q.valid_until
    _validate_quotation_terms(req, new_quantity, new_valid_until)

    for field in payload.model_fields_set:
        setattr(q, field, getattr(payload, field))
    q.total_price = round_money(new_unit_price * new_quantity)

    db.commit()
    db.refresh(q)
    return _to_quotation_out(db, q)


def upload_quotation_supporting_file(
    db: Session,
    vendor_user: User,
    quotation_id: int,
    original_filename: str,
    content: bytes,
) -> QuotationOut:
    q = db.get(Quotation, quotation_id)
    if q is None or not vendor_user.vendor_id or q.vendor_id != vendor_user.vendor_id:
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
        db.commit()
        db.refresh(q)
        return _to_quotation_out(db, q)
    except Exception:
        db.rollback()
        delete_document_best_effort(stored_ref)
        raise


def get_quotation_file_for_download(
    db: Session, viewer: User, quotation_id: int
) -> tuple[Quotation, bytes]:
    q = db.get(Quotation, quotation_id)
    if q is None or not q.supporting_stored_filename:
        raise AppError(status_code=404, code="NOT_FOUND", message="Supporting file not found.")

    if viewer.role == UserRole.VENDOR.value:
        if not viewer.vendor_id or q.vendor_id != viewer.vendor_id:
            raise AppError(status_code=404, code="NOT_FOUND", message="Supporting file not found.")
    elif viewer.role == UserRole.PROCUREMENT_OFFICER.value:
        req = db.get(Requirement, q.requirement_id)
        if (
            req is None
            or req.created_by != viewer.id
            or req.status in {RequirementStatus.DRAFT.value, RequirementStatus.PUBLISHED.value}
            or q.status != QuotationStatus.SUBMITTED.value
        ):
            raise AppError(status_code=404, code="NOT_FOUND", message="Supporting file not found.")
    elif viewer.role == UserRole.APPROVER.value:
        purchase_stmt = select(Purchase.id).where(Purchase.quotation_id == q.id)
        if viewer.approval_limit is not None:
            purchase_stmt = purchase_stmt.where(Purchase.amount <= viewer.approval_limit)
        if db.scalar(purchase_stmt) is None:
            raise AppError(status_code=404, code="NOT_FOUND", message="Supporting file not found.")

    content = read_document_bytes(q.supporting_stored_filename)
    return q, content


def submit_quotation(
    db: Session, vendor_user: User, quotation_id: int
) -> QuotationOut:
    q = db.get(Quotation, quotation_id)
    if q is None or not vendor_user.vendor_id or q.vendor_id != vendor_user.vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Quotation not found.")

    if q.status != QuotationStatus.DRAFT.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Quotation has already been submitted.",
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
    db.add(
        AuditLog(
            actor_id=vendor_user.id,
            action="QUOTATION_SUBMITTED",
            entity_type="QUOTATION",
            entity_id=str(q.id),
            details={"requirement_id": req.id, "from_status": "DRAFT", "to_status": "SUBMITTED"},
        )
    )
    db.commit()
    db.refresh(q)
    return _to_quotation_out(db, q)


def list_requirement_quotations(
    db: Session, officer: User, requirement_id: int
) -> RequirementQuotationsResponse:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    if req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can view quotations.",
        )

    # Sealed rule (§5.5): before close, show ONLY whether invited vendors have submitted
    if req.status == RequirementStatus.PUBLISHED.value:
        rows = db.execute(
            select(Invitation, Vendor.legal_name, Quotation)
            .join(Vendor, Vendor.id == Invitation.vendor_id)
            .outerjoin(Quotation, Quotation.invitation_id == Invitation.id)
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
    if req.quotation_deadline is None or now < req.quotation_deadline:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Cannot close quotations before the quotation deadline.",
        )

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
    db.add(
        AuditLog(
            actor_id=officer.id,
            action="QUOTATIONS_CLOSED",
            entity_type="REQUIREMENT",
            entity_id=str(req.id),
            details={
                "from_status": from_status,
                "to_status": target_status,
                "submitted_count": submitted_count,
            },
        )
    )
    db.commit()
    db.refresh(req)
    return _build_detail_out(db, req, officer)
