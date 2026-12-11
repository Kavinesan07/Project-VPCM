from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select, true
from sqlalchemy.orm import Session

from app.core.clock import now_utc
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.jurisdiction import round_money
from app.dbmodel.enums import CriterionType, RequirementStatus, UserRole, VendorStatus
from app.dbmodel.models import (
    AuditLog,
    Category,
    EvaluationCriterion,
    Invitation,
    Purchase,
    Requirement,
    User,
    Vendor,
)
from app.schemas.requirement import (
    CategoryCreateRequest,
    CriterionOut,
    InvitationOut,
    RequirementCancelRequest,
    RequirementCreateRequest,
    RequirementDetailOut,
    RequirementListItemOut,
    RequirementPatchRequest,
)

REQUIREMENT_TRANSITIONS: dict[tuple[str, str], str] = {
    (RequirementStatus.DRAFT.value, "publish"): RequirementStatus.PUBLISHED.value,
    (RequirementStatus.PUBLISHED.value, "close-quotations"): RequirementStatus.UNDER_EVALUATION.value,
    (RequirementStatus.DRAFT.value, "cancel"): RequirementStatus.CANCELLED.value,
    (RequirementStatus.PUBLISHED.value, "cancel"): RequirementStatus.CANCELLED.value,
    (RequirementStatus.UNDER_EVALUATION.value, "cancel"): RequirementStatus.CANCELLED.value,
}


def _require_active_category(db: Session, category_id: int) -> Category:
    category = db.get(Category, category_id)
    if category is None or not category.is_active:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Category is missing or inactive.",
            details=[{"field": "category_id", "message": "Must select an active category."}],
        )
    return category


def _require_owner(req: Requirement, user: User) -> None:
    if req.created_by != user.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can perform this action.",
        )


def _compute_estimated_total(
    quantity: int | None, estimated_unit_price: Decimal | None
) -> Decimal | None:
    if quantity is None or estimated_unit_price is None:
        return None
    return round_money(Decimal(quantity) * estimated_unit_price)


def _build_detail_out(
    db: Session, req: Requirement, viewer: User
) -> RequirementDetailOut:
    category = db.get(Category, req.category_id)
    criteria = list(
        db.scalars(
            select(EvaluationCriterion)
            .where(EvaluationCriterion.requirement_id == req.id)
            .order_by(EvaluationCriterion.id.asc())
        ).all()
    )

    invitations_out: list[InvitationOut] = []
    if viewer.role in {UserRole.PROCUREMENT_OFFICER.value, UserRole.ADMIN.value}:
        rows = db.execute(
            select(Invitation, Vendor.legal_name)
            .join(Vendor, Vendor.id == Invitation.vendor_id)
            .where(Invitation.requirement_id == req.id)
            .order_by(Invitation.id.asc())
        ).all()
        invitations_out = [
            InvitationOut(
                id=inv.id,
                requirement_id=inv.requirement_id,
                vendor_id=inv.vendor_id,
                vendor_name=legal_name,
                invited_by=inv.invited_by,
                created_at=inv.created_at,
            )
            for inv, legal_name in rows
        ]

    return RequirementDetailOut(
        id=req.id,
        title=req.title,
        description=req.description,
        category_id=req.category_id,
        category_name=category.name if category else None,
        created_by=req.created_by,
        quantity=req.quantity,
        unit_of_measure=req.unit_of_measure,
        estimated_unit_price=req.estimated_unit_price,
        estimated_total=req.estimated_total,
        currency=req.currency,
        specifications=req.specifications,
        delivery_location=req.delivery_location,
        quotation_deadline=req.quotation_deadline,
        delivery_target=req.delivery_target,
        status=req.status,
        cancel_reason=req.cancel_reason,
        version=req.version,
        published_at=req.published_at,
        closed_at=req.closed_at,
        created_at=req.created_at,
        updated_at=req.updated_at,
        criteria=[CriterionOut.model_validate(c) for c in criteria],
        invitations=invitations_out,
    )


# ---------------------------------------------------------------------------  Categories


def list_categories(db: Session, *, include_inactive: bool = False) -> list[Category]:
    stmt = select(Category)
    if not include_inactive:
        stmt = stmt.where(Category.is_active == true())
    return list(db.scalars(stmt.order_by(Category.name.asc())).all())


def create_category(db: Session, admin: User, payload: CategoryCreateRequest) -> Category:
    existing = db.scalar(
        select(Category).where(func.lower(Category.name) == payload.name.lower())
    )
    if existing is not None:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Category already exists.",
            details=[{"field": "name", "message": "Category name must be unique."}],
        )

    cat = Category(name=payload.name, is_active=payload.is_active)
    db.add(cat)
    db.flush()

    db.add(
        AuditLog(
            actor_id=admin.id,
            action="CATEGORY_CREATED",
            entity_type="CATEGORY",
            entity_id=str(cat.id),
            details={"name": cat.name, "is_active": cat.is_active},
        )
    )
    db.commit()
    db.refresh(cat)
    return cat


# ---------------------------------------------------------------------------Requirements


def create_requirement(
    db: Session, officer: User, payload: RequirementCreateRequest
) -> RequirementDetailOut:
    _require_active_category(db, payload.category_id)

    est_total = _compute_estimated_total(payload.quantity, payload.estimated_unit_price)
    req = Requirement(
        title=payload.title,
        description=payload.description,
        category_id=payload.category_id,
        created_by=officer.id,
        quantity=payload.quantity,
        unit_of_measure=payload.unit_of_measure.value if payload.unit_of_measure else None,
        estimated_unit_price=payload.estimated_unit_price,
        estimated_total=est_total,
        currency=settings.APP_CURRENCY,
        specifications=payload.specifications,
        delivery_location=payload.delivery_location,
        quotation_deadline=payload.quotation_deadline,
        delivery_target=payload.delivery_target,
        status=RequirementStatus.DRAFT.value,
        version=1,
    )
    db.add(req)
    db.flush()

    if payload.criteria:
        for item in payload.criteria:
            db.add(
                EvaluationCriterion(
                    requirement_id=req.id,
                    name=item.name,
                    criterion_type=item.criterion_type.value,
                    weight=item.weight,
                )
            )

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="REQUIREMENT_CREATED",
            entity_type="REQUIREMENT",
            entity_id=str(req.id),
            details={"to_status": RequirementStatus.DRAFT.value, "title": req.title},
        )
    )
    db.commit()
    db.refresh(req)
    return _build_detail_out(db, req, officer)


def list_requirements(
    db: Session,
    viewer: User,
    *,
    status: RequirementStatus | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    stmt = select(Requirement, Category.name).join(
        Category, Category.id == Requirement.category_id
    )
    count_stmt = select(func.count()).select_from(Requirement)

    if viewer.role == UserRole.VENDOR.value:
        if not viewer.vendor_id:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        invited_req_ids = select(Invitation.requirement_id).where(
            Invitation.vendor_id == viewer.vendor_id
        )
        stmt = stmt.where(
            Requirement.id.in_(invited_req_ids),
            Requirement.status != RequirementStatus.DRAFT.value,
        )
        count_stmt = count_stmt.where(
            Requirement.id.in_(invited_req_ids),
            Requirement.status != RequirementStatus.DRAFT.value,
        )
    elif viewer.role == UserRole.APPROVER.value:
        linked_req_ids = select(Purchase.requirement_id)
        if viewer.approval_limit is not None:
            linked_req_ids = linked_req_ids.where(Purchase.amount <= viewer.approval_limit)
        stmt = stmt.where(Requirement.id.in_(linked_req_ids))
        count_stmt = count_stmt.where(Requirement.id.in_(linked_req_ids))

    if status is not None:
        if viewer.role == UserRole.VENDOR.value and status == RequirementStatus.DRAFT:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        stmt = stmt.where(Requirement.status == status.value)
        count_stmt = count_stmt.where(Requirement.status == status.value)

    total = db.scalar(count_stmt) or 0
    rows = db.execute(
        stmt.order_by(Requirement.created_at.desc(), Requirement.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [
        RequirementListItemOut(
            id=req.id,
            title=req.title,
            category_id=req.category_id,
            category_name=cat_name,
            created_by=req.created_by,
            quantity=req.quantity,
            unit_of_measure=req.unit_of_measure,
            estimated_total=req.estimated_total,
            currency=req.currency,
            quotation_deadline=req.quotation_deadline,
            delivery_target=req.delivery_target,
            status=req.status,
            version=req.version,
            created_at=req.created_at,
        )
        for req, cat_name in rows
    ]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def get_requirement_detail(
    db: Session, viewer: User, requirement_id: int
) -> RequirementDetailOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    if viewer.role == UserRole.VENDOR.value:
        if req.status == RequirementStatus.DRAFT.value or not viewer.vendor_id:
            raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")
        inv = db.scalar(
            select(Invitation.id).where(
                Invitation.requirement_id == req.id,
                Invitation.vendor_id == viewer.vendor_id,
            )
        )
        if inv is None:
            raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")
    elif viewer.role == UserRole.APPROVER.value:
        purchase_stmt = select(Purchase.id).where(Purchase.requirement_id == req.id)
        if viewer.approval_limit is not None:
            purchase_stmt = purchase_stmt.where(Purchase.amount <= viewer.approval_limit)
        if db.scalar(purchase_stmt) is None:
            raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    return _build_detail_out(db, req, viewer)


def update_requirement_draft(
    db: Session, officer: User, requirement_id: int, payload: RequirementPatchRequest
) -> RequirementDetailOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    _require_owner(req, officer)

    if req.status != RequirementStatus.DRAFT.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Requirement cannot be edited in status {req.status}.",
        )

    if payload.version != req.version:
        raise AppError(
            status_code=409,
            code="STALE_VERSION",
            message="Requirement was changed by someone else. Reload and try again.",
        )

    if payload.category_id is not None:
        _require_active_category(db, payload.category_id)

    fields_to_update = payload.model_fields_set - {"version", "criteria"}
    for field in fields_to_update:
        val = getattr(payload, field)
        if field == "unit_of_measure" and val is not None:
            val = val.value
        setattr(req, field, val)

    req.estimated_total = _compute_estimated_total(req.quantity, req.estimated_unit_price)

    if "criteria" in payload.model_fields_set:
        db.execute(
            delete(EvaluationCriterion).where(EvaluationCriterion.requirement_id == req.id)
        )
        db.flush()
        if payload.criteria:
            for item in payload.criteria:
                db.add(
                    EvaluationCriterion(
                        requirement_id=req.id,
                        name=item.name,
                        criterion_type=item.criterion_type.value,
                        weight=item.weight,
                    )
                )

    req.version += 1
    db.add(
        AuditLog(
            actor_id=officer.id,
            action="REQUIREMENT_UPDATED",
            entity_type="REQUIREMENT",
            entity_id=str(req.id),
            details={"version": req.version},
        )
    )
    db.commit()
    db.refresh(req)
    return _build_detail_out(db, req, officer)


def publish_requirement(
    db: Session, officer: User, requirement_id: int
) -> RequirementDetailOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    _require_owner(req, officer)

    target_status = REQUIREMENT_TRANSITIONS.get((req.status, "publish"))
    if target_status is None:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Requirement cannot be published from status {req.status}.",
        )

    errors: list[dict[str, str]] = []
    category = db.get(Category, req.category_id)
    if category is None or not category.is_active:
        errors.append({"field": "category_id", "message": "Category must be active."})

    required_fields = [
        ("description", "Description (30-2000 chars) is required."),
        ("quantity", "Quantity is required."),
        ("unit_of_measure", "Unit of measure is required."),
        ("estimated_unit_price", "Estimated unit price is required."),
        ("specifications", "Specifications (20-3000 chars) are required."),
        ("delivery_location", "Delivery location is required."),
        ("quotation_deadline", "Quotation deadline is required."),
        ("delivery_target", "Delivery target date is required."),
    ]
    for fname, msg in required_fields:
        if getattr(req, fname) is None:
            errors.append({"field": fname, "message": msg})

    now = now_utc()
    if req.quotation_deadline is not None:
        if req.quotation_deadline < now + timedelta(hours=24):
            errors.append(
                {
                    "field": "quotation_deadline",
                    "message": "Quotation deadline must be at least 24 hours in the future.",
                }
            )
        if req.delivery_target is not None:
            min_delivery = req.quotation_deadline.date() + timedelta(days=7)
            if req.delivery_target < min_delivery:
                errors.append(
                    {
                        "field": "delivery_target",
                        "message": "Delivery target must be at least 7 days after quotation deadline.",
                    }
                )

    criteria = list(
        db.scalars(
            select(EvaluationCriterion).where(EvaluationCriterion.requirement_id == req.id)
        ).all()
    )
    if len(criteria) < 2 or len(criteria) > 5:
        errors.append({"field": "criteria", "message": "Between 2 and 5 criteria are required."})
    elif sum(c.weight for c in criteria) != 100:
        errors.append({"field": "criteria", "message": "Criteria weights must sum to 100."})
    elif sum(1 for c in criteria if c.criterion_type == CriterionType.PRICE.value) != 1:
        errors.append({"field": "criteria", "message": "Exactly one PRICE criterion is required."})

    inv_count = db.scalar(
        select(func.count()).select_from(Invitation).where(Invitation.requirement_id == req.id)
    ) or 0
    if inv_count < 2:
        errors.append(
            {
                "field": "invitations",
                "message": "At least 2 approved vendors must be invited before publishing.",
            }
        )

    if errors:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Requirement could not be published.",
            details=errors,
        )

    from_status = req.status
    req.status = target_status
    req.published_at = now
    req.estimated_total = _compute_estimated_total(req.quantity, req.estimated_unit_price)

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="REQUIREMENT_PUBLISHED",
            entity_type="REQUIREMENT",
            entity_id=str(req.id),
            details={"from_status": from_status, "to_status": target_status},
        )
    )
    db.commit()
    db.refresh(req)
    return _build_detail_out(db, req, officer)


def cancel_requirement(
    db: Session, officer: User, requirement_id: int, payload: RequirementCancelRequest
) -> RequirementDetailOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    _require_owner(req, officer)

    target_status = REQUIREMENT_TRANSITIONS.get((req.status, "cancel"))
    if target_status is None:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Requirement cannot be cancelled from status {req.status}.",
        )

    from_status = req.status
    req.status = target_status
    req.cancel_reason = payload.reason

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="REQUIREMENT_CANCELLED",
            entity_type="REQUIREMENT",
            entity_id=str(req.id),
            details={"from_status": from_status, "to_status": target_status},
        )
    )
    db.commit()
    db.refresh(req)
    return _build_detail_out(db, req, officer)


# --------------------------------------------------------------------------- Invitations

def invite_vendor(
    db: Session, officer: User, requirement_id: int, vendor_id: int
) -> InvitationOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    _require_owner(req, officer)

    if req.status == RequirementStatus.PUBLISHED.value:
        if req.quotation_deadline is None or now_utc() >= req.quotation_deadline:
            raise AppError(
                status_code=409,
                code="DEADLINE_PASSED",
                message="Cannot invite vendors after the quotation deadline.",
            )
    elif req.status != RequirementStatus.DRAFT.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Vendors cannot be invited in status {req.status}.",
        )

    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    if vendor.status != VendorStatus.APPROVED.value:
        raise AppError(
            status_code=422,
            code="VENDOR_NOT_ELIGIBLE",
            message="Only APPROVED vendors can be invited.",
            details=[{"field": "vendor_id", "message": "Vendor is not APPROVED."}],
        )

    existing = db.scalar(
        select(Invitation.id).where(
            Invitation.requirement_id == req.id,
            Invitation.vendor_id == vendor.id,
        )
    )
    if existing is not None:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Vendor is already invited to this requirement.",
        )

    inv = Invitation(
        requirement_id=req.id,
        vendor_id=vendor.id,
        invited_by=officer.id,
    )
    db.add(inv)
    db.flush()

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="VENDOR_INVITED",
            entity_type="INVITATION",
            entity_id=str(inv.id),
            details={"requirement_id": req.id, "vendor_id": vendor.id},
        )
    )
    db.commit()
    db.refresh(inv)
    return InvitationOut(
        id=inv.id,
        requirement_id=inv.requirement_id,
        vendor_id=inv.vendor_id,
        vendor_name=vendor.legal_name,
        invited_by=inv.invited_by,
        created_at=inv.created_at,
    )


def remove_invitation(
    db: Session, officer: User, requirement_id: int, invitation_id: int
) -> None:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    _require_owner(req, officer)

    if req.status != RequirementStatus.DRAFT.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Invitations can only be removed while the requirement is DRAFT.",
        )

    inv = db.scalar(
        select(Invitation).where(
            Invitation.id == invitation_id,
            Invitation.requirement_id == req.id,
        )
    )
    if inv is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Invitation not found.")

    db.delete(inv)
    db.commit()
