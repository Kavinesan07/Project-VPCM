from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select, true
from sqlalchemy.orm import Session

from app.core.clock import now_utc
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.jurisdiction import round_money
from app.core.rbac import get_user_role_names, resolve_vendor_context
from app.dbmodel.enums import CriterionType, RequirementStatus, UserRole, VendorStatus
from app.dbmodel.models import (
    Category,
    EvaluationCriterion,
    Invitation,
    Purchase,
    Requirement,
    RequirementItem,
    RequirementVersion,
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
    RequirementItemInput,
    RequirementItemOut,
    RequirementItemPatchRequest,
    RequirementListItemOut,
    RequirementPatchRequest,
)
from app.schemas.vendor import VersionCompareOut, VersionDiffItemOut
from app.services.audit_helper import write_audit
from app.services.notification_service import get_vendor_user_ids, notify_users

REQUIREMENT_TRANSITIONS: dict[tuple[str, str], str] = {
    (RequirementStatus.DRAFT.value, "publish"): RequirementStatus.PUBLISHED.value,
    (RequirementStatus.PUBLISHED.value, "close-quotations"): RequirementStatus.UNDER_EVALUATION.value,
    (RequirementStatus.DRAFT.value, "cancel"): RequirementStatus.CANCELLED.value,
    (RequirementStatus.PUBLISHED.value, "cancel"): RequirementStatus.CANCELLED.value,
    (RequirementStatus.UNDER_EVALUATION.value, "cancel"): RequirementStatus.CANCELLED.value,
}


# --------------------------- Internal helper (_require_active_category) | Used by: create_requirement, update_requirement_draft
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


# ------------------------ Internal helper (_require_owner) | Used by: _require_editable_draft, cancel_requirement, invite_vendor
def _require_owner(req: Requirement, user: User) -> None:
    if req.created_by != user.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can perform this action.",
        )


# ------------------------ Internal helper (_compute_estimated_total) | Used by: create_requirement, publish_requirement, update_requirement_draft
def _compute_estimated_total(
    quantity: int | None, estimated_unit_price: Decimal | None
) -> Decimal | None:
    if quantity is None or estimated_unit_price is None:
        return None
    return round_money(Decimal(quantity) * estimated_unit_price)


# ------------------------ Internal helper (_requirement_items) | Used by: _build_detail_out, _build_requirement_snapshot, add_requirement_item
def _requirement_items(db: Session, requirement_id: int) -> list[RequirementItem]:
    return list(
        db.scalars(
            select(RequirementItem)
            .where(RequirementItem.requirement_id == requirement_id)
            .order_by(RequirementItem.line_number.asc(), RequirementItem.id.asc())
        ).all()
    )


# ------------------------ Internal helper (_sync_requirement_summary_from_items) | Used by: _replace_requirement_items, add_requirement_item, delete_requirement_item
def _sync_requirement_summary_from_items(
    req: Requirement, items: list[RequirementItem]
) -> None:
    if not items:
        return
    total_qty = sum(item.quantity for item in items)
    total_est = round_money(sum((item.estimated_total for item in items), Decimal(0)))
    req.quantity = total_qty
    req.estimated_total = total_est
    req.unit_of_measure = items[0].unit_of_measure
    if len(items) == 1:
        req.estimated_unit_price = items[0].estimated_unit_price
    else:
        req.estimated_unit_price = round_money(total_est / Decimal(total_qty))


# ------------------------- Internal helper (_replace_requirement_items) | Used by: create_requirement, update_requirement_draft
def _replace_requirement_items(
    db: Session, req: Requirement, items_in: list[RequirementItemInput]
) -> list[RequirementItem]:
    db.execute(delete(RequirementItem).where(RequirementItem.requirement_id == req.id))
    db.flush()
    created: list[RequirementItem] = []
    for idx, item in enumerate(items_in, start=1):
        line_total = round_money(Decimal(item.quantity) * item.estimated_unit_price)
        row = RequirementItem(
            requirement_id=req.id,
            line_number=idx,
            description=item.description,
            quantity=item.quantity,
            unit_of_measure=item.unit_of_measure.value,
            estimated_unit_price=item.estimated_unit_price,
            estimated_total=line_total,
        )
        db.add(row)
        created.append(row)
    db.flush()
    _sync_requirement_summary_from_items(req, created)
    return created


# ------------------------ Internal helper (_build_requirement_snapshot) | Used by: _record_requirement_version, add_requirement_item, delete_requirement_item
def _build_requirement_snapshot(db: Session, req: Requirement) -> dict[str, Any]:
    criteria = list(
        db.scalars(
            select(EvaluationCriterion)
            .where(EvaluationCriterion.requirement_id == req.id)
            .order_by(EvaluationCriterion.id.asc())
        ).all()
    )
    items = _requirement_items(db, req.id)
    return {
        "title": req.title,
        "description": req.description,
        "category_id": req.category_id,
        "quantity": req.quantity,
        "unit_of_measure": req.unit_of_measure,
        "estimated_unit_price": (
            str(req.estimated_unit_price) if req.estimated_unit_price is not None else None
        ),
        "estimated_total": (
            str(req.estimated_total) if req.estimated_total is not None else None
        ),
        "specifications": req.specifications,
        "delivery_location": req.delivery_location,
        "quotation_deadline": (
            req.quotation_deadline.isoformat() if req.quotation_deadline is not None else None
        ),
        "delivery_target": (
            req.delivery_target.isoformat() if req.delivery_target is not None else None
        ),
        "status": req.status,
        "criteria": [
            {
                "name": c.name,
                "criterion_type": c.criterion_type,
                "weight": c.weight,
            }
            for c in criteria
        ],
        "items": [
            {
                "line_number": i.line_number,
                "description": i.description,
                "quantity": i.quantity,
                "unit_of_measure": i.unit_of_measure,
                "estimated_unit_price": str(i.estimated_unit_price),
                "estimated_total": str(i.estimated_total),
            }
            for i in items
        ],
    }


# ------------------------ Internal helper (_record_requirement_version) | Used by: add_requirement_item, create_requirement, delete_requirement_item
def _record_requirement_version(
    db: Session, req: Requirement, changed_by: int, *, change_reason: str | None = None
) -> None:
    db.add(
        RequirementVersion(
            requirement_id=req.id,
            version_number=req.version,
            snapshot=_build_requirement_snapshot(db, req),
            change_reason=change_reason,
            changed_by=changed_by,
        )
    )


# ---------------------------------------------------------------------- Service helper | Used by: services/quotation_service.py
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
    items = _requirement_items(db, req.id)

    viewer_roles = get_user_role_names(db, viewer)
    invitations_out: list[InvitationOut] = []
    if viewer_roles & {
        UserRole.PROCUREMENT_OFFICER.value,
        UserRole.ADMIN.value,
        UserRole.AUDITOR.value,
    }:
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
        items=[RequirementItemOut.model_validate(i) for i in items],
        invitations=invitations_out,
    )


# ---------------------------------------------------------------------------  Categories


# -------------------------------------------------------------- Used by routes: GET /api/v1/categories (requirements.py) [READ]
def list_categories(db: Session, *, include_inactive: bool = False) -> list[Category]:
    stmt = select(Category)
    if not include_inactive:
        stmt = stmt.where(Category.is_active == true())
    return list(db.scalars(stmt.order_by(Category.name.asc())).all())


# ----------------------------------------------------------- Used by routes: POST /api/v1/categories (requirements.py) [CREATE]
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

    write_audit(
        db,
        actor_id=admin.id,
        action="CATEGORY_CREATED",
        entity_type="CATEGORY",
        entity_id=cat.id,
        details={"name": cat.name, "is_active": cat.is_active},
    )
    db.commit()
    db.refresh(cat)
    return cat


# ---------------------------------------------------------------------------Requirements


# --------------------------------------------------------- Used by routes: POST /api/v1/requirements (requirements.py) [CREATE]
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
    if payload.items:
        _replace_requirement_items(db, req, payload.items)

    db.flush()
    _record_requirement_version(db, req, officer.id)

    write_audit(
        db,
        actor_id=officer.id,
        action="REQUIREMENT_CREATED",
        entity_type="REQUIREMENT",
        entity_id=req.id,
        details={"to_status": RequirementStatus.DRAFT.value, "title": req.title},
    )
    db.commit()
    db.refresh(req)
    return _build_detail_out(db, req, officer)


# ------------------------------------------------------------ Used by routes: GET /api/v1/requirements (requirements.py) [READ]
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

    viewer_roles = get_user_role_names(db, viewer)
    if viewer_roles == {UserRole.VENDOR.value}:
        own_vid, _ = resolve_vendor_context(db, viewer)
        if not own_vid:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        invited_req_ids = select(Invitation.requirement_id).where(
            Invitation.vendor_id == own_vid,
            Invitation.is_withdrawn == False,
        )
        stmt = stmt.where(
            Requirement.id.in_(invited_req_ids),
            Requirement.status != RequirementStatus.DRAFT.value,
        )
        count_stmt = count_stmt.where(
            Requirement.id.in_(invited_req_ids),
            Requirement.status != RequirementStatus.DRAFT.value,
        )
    elif viewer_roles <= {UserRole.APPROVER.value, UserRole.SENIOR_FINANCE_APPROVER.value}:
        linked_req_ids = select(Purchase.requirement_id)
        if viewer.approval_limit is not None:
            linked_req_ids = linked_req_ids.where(Purchase.amount <= viewer.approval_limit)
        stmt = stmt.where(Requirement.id.in_(linked_req_ids))
        count_stmt = count_stmt.where(Requirement.id.in_(linked_req_ids))

    if status is not None:
        if viewer_roles == {UserRole.VENDOR.value} and status == RequirementStatus.DRAFT:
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


# ------------------------------------------- Used by routes: GET /api/v1/requirements/{requirement_id} (requirements.py) [READ]
def get_requirement_detail(
    db: Session, viewer: User, requirement_id: int
) -> RequirementDetailOut:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    viewer_roles = get_user_role_names(db, viewer)
    if viewer_roles == {UserRole.VENDOR.value}:
        own_vid, _ = resolve_vendor_context(db, viewer)
        if req.status == RequirementStatus.DRAFT.value or not own_vid:
            raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")
        inv = db.scalar(
            select(Invitation.id).where(
                Invitation.requirement_id == req.id,
                Invitation.vendor_id == own_vid,
                Invitation.is_withdrawn == False,
            )
        )
        if inv is None:
            raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")
    elif viewer_roles <= {UserRole.APPROVER.value, UserRole.SENIOR_FINANCE_APPROVER.value}:
        purchase_stmt = select(Purchase.id).where(Purchase.requirement_id == req.id)
        if viewer.approval_limit is not None:
            purchase_stmt = purchase_stmt.where(Purchase.amount <= viewer.approval_limit)
        if db.scalar(purchase_stmt) is None:
            raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")

    return _build_detail_out(db, req, viewer)


# --------------------------------------- Used by routes: PATCH /api/v1/requirements/{requirement_id} (requirements.py) [UPDATE]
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

    old_snapshot = _build_requirement_snapshot(db, req)
    fields_to_update = payload.model_fields_set - {"version", "change_reason", "criteria", "items"}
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

    if "items" in payload.model_fields_set and payload.items is not None:
        _replace_requirement_items(db, req, payload.items)
    elif _requirement_items(db, req.id):
        _sync_requirement_summary_from_items(req, _requirement_items(db, req.id))

    db.flush()
    req.version += 1
    _record_requirement_version(db, req, officer.id, change_reason=payload.change_reason)
    new_snapshot = _build_requirement_snapshot(db, req)
    diffs = {
        k: {"old": old_snapshot.get(k), "new": new_snapshot.get(k)}
        for k in old_snapshot
        if old_snapshot.get(k) != new_snapshot.get(k)
    }

    write_audit(
        db,
        actor_id=officer.id,
        action="REQUIREMENT_UPDATED",
        entity_type="REQUIREMENT",
        entity_id=req.id,
        details={"version": req.version, "changes": diffs},
    )
    db.commit()
    db.refresh(req)
    return _build_detail_out(db, req, officer)


# ------------------------------------- Used by routes: GET /api/v1/requirements/{requirement_id}/items (requirements.py) [READ]
def list_requirement_items(
    db: Session, viewer: User, requirement_id: int
) -> list[RequirementItemOut]:
    detail = get_requirement_detail(db, viewer, requirement_id)
    return detail.items


# ------------------------ Internal helper (_require_editable_draft) | Used by: add_requirement_item, delete_requirement_item, update_requirement_item
def _require_editable_draft(db: Session, officer: User, requirement_id: int) -> Requirement:
    req = db.get(Requirement, requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")
    _require_owner(req, officer)
    if req.status != RequirementStatus.DRAFT.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Requirement items cannot be edited in status {req.status}.",
        )
    return req


# ---------------------------------- Used by routes: POST /api/v1/requirements/{requirement_id}/items (requirements.py) [CREATE]
def add_requirement_item(
    db: Session, officer: User, requirement_id: int, payload: RequirementItemInput
) -> RequirementItemOut:
    req = _require_editable_draft(db, officer, requirement_id)
    existing = _requirement_items(db, req.id)
    if len(existing) >= 20:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="A requirement can have at most 20 line items.",
        )

    old_snapshot = _build_requirement_snapshot(db, req)
    next_line = (existing[-1].line_number + 1) if existing else 1
    line_total = round_money(Decimal(payload.quantity) * payload.estimated_unit_price)
    row = RequirementItem(
        requirement_id=req.id,
        line_number=next_line,
        description=payload.description,
        quantity=payload.quantity,
        unit_of_measure=payload.unit_of_measure.value,
        estimated_unit_price=payload.estimated_unit_price,
        estimated_total=line_total,
    )
    db.add(row)
    db.flush()

    all_items = [*existing, row]
    _sync_requirement_summary_from_items(req, all_items)
    req.version += 1
    _record_requirement_version(db, req, officer.id, change_reason="Added requirement item")
    new_snapshot = _build_requirement_snapshot(db, req)
    write_audit(
        db,
        actor_id=officer.id,
        action="REQUIREMENT_UPDATED",
        entity_type="REQUIREMENT",
        entity_id=req.id,
        details={
            "version": req.version,
            "changes": {"items": {"old": old_snapshot.get("items"), "new": new_snapshot.get("items")}},
        },
    )
    db.commit()
    db.refresh(row)
    return RequirementItemOut.model_validate(row)


# ------------------------ Used by routes: PATCH /api/v1/requirements/{requirement_id}/items/{item_id} (requirements.py) [UPDATE]
def update_requirement_item(
    db: Session,
    officer: User,
    requirement_id: int,
    item_id: int,
    payload: RequirementItemPatchRequest,
) -> RequirementItemOut:
    req = _require_editable_draft(db, officer, requirement_id)
    if payload.version is not None and payload.version != req.version:
        raise AppError(
            status_code=409,
            code="STALE_VERSION",
            message="Requirement was changed by someone else. Reload and try again.",
        )

    row = db.scalar(
        select(RequirementItem).where(
            RequirementItem.id == item_id,
            RequirementItem.requirement_id == req.id,
        )
    )
    if row is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement item not found.")

    old_snapshot = _build_requirement_snapshot(db, req)
    for field in payload.model_fields_set - {"version", "change_reason"}:
        val = getattr(payload, field)
        if field == "unit_of_measure" and val is not None:
            val = val.value
        setattr(row, field, val)
    row.estimated_total = round_money(Decimal(row.quantity) * row.estimated_unit_price)
    db.flush()

    _sync_requirement_summary_from_items(req, _requirement_items(db, req.id))
    req.version += 1
    _record_requirement_version(db, req, officer.id, change_reason=payload.change_reason)
    new_snapshot = _build_requirement_snapshot(db, req)
    write_audit(
        db,
        actor_id=officer.id,
        action="REQUIREMENT_UPDATED",
        entity_type="REQUIREMENT",
        entity_id=req.id,
        details={
            "version": req.version,
            "changes": {"items": {"old": old_snapshot.get("items"), "new": new_snapshot.get("items")}},
        },
    )
    db.commit()
    db.refresh(row)
    return RequirementItemOut.model_validate(row)


# ------------------------ Used by routes: DELETE /api/v1/requirements/{requirement_id}/items/{item_id} (requirements.py) [DELETE]
def delete_requirement_item(
    db: Session, officer: User, requirement_id: int, item_id: int
) -> None:
    req = _require_editable_draft(db, officer, requirement_id)
    items = _requirement_items(db, req.id)
    target = next((i for i in items if i.id == item_id), None)
    if target is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement item not found.")
    if len(items) <= 1:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Requirement must keep at least 1 line item when using line items.",
        )

    old_snapshot = _build_requirement_snapshot(db, req)
    db.delete(target)
    db.flush()

    remaining = _requirement_items(db, req.id)
    for idx, item in enumerate(remaining, start=1):
        item.line_number = idx
    db.flush()

    _sync_requirement_summary_from_items(req, remaining)
    req.version += 1
    _record_requirement_version(db, req, officer.id, change_reason="Removed requirement item")
    new_snapshot = _build_requirement_snapshot(db, req)
    write_audit(
        db,
        actor_id=officer.id,
        action="REQUIREMENT_UPDATED",
        entity_type="REQUIREMENT",
        entity_id=req.id,
        details={
            "version": req.version,
            "changes": {"items": {"old": old_snapshot.get("items"), "new": new_snapshot.get("items")}},
        },
    )
    db.commit()


# ---------------------------------- Used by routes: GET /api/v1/requirements/{requirement_id}/versions (requirements.py) [READ]
def list_requirement_versions(
    db: Session, viewer: User, requirement_id: int
) -> list[RequirementVersion]:
    get_requirement_detail(db, viewer, requirement_id)
    return list(
        db.scalars(
            select(RequirementVersion)
            .where(RequirementVersion.requirement_id == requirement_id)
            .order_by(RequirementVersion.version_number.desc())
        ).all()
    )


# -------------------------- Used by routes: GET /api/v1/requirements/{requirement_id}/versions/compare (requirements.py) [READ]
def compare_requirement_versions(
    db: Session, viewer: User, requirement_id: int, from_version: int, to_version: int
) -> VersionCompareOut:
    get_requirement_detail(db, viewer, requirement_id)
    v_from = db.scalar(
        select(RequirementVersion).where(
            RequirementVersion.requirement_id == requirement_id,
            RequirementVersion.version_number == from_version,
        )
    )
    v_to = db.scalar(
        select(RequirementVersion).where(
            RequirementVersion.requirement_id == requirement_id,
            RequirementVersion.version_number == to_version,
        )
    )
    if v_from is None or v_to is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement version not found.")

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
        entity_type="REQUIREMENT",
        entity_id=requirement_id,
        from_version=from_version,
        to_version=to_version,
        differences=diffs,
    )


# -------------------------------- Used by routes: POST /api/v1/requirements/{requirement_id}/publish (requirements.py) [ACTION]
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

    items = _requirement_items(db, req.id)
    if items:
        _sync_requirement_summary_from_items(req, items)

    required_fields = [
        ("description", "Description (30-2000 chars) is required."),
        ("specifications", "Specifications (20-3000 chars) are required."),
        ("delivery_location", "Delivery location is required."),
        ("quotation_deadline", "Quotation deadline is required."),
        ("delivery_target", "Delivery target date is required."),
    ]
    if not items:
        required_fields.extend(
            [
                ("quantity", "Quantity is required."),
                ("unit_of_measure", "Unit of measure is required."),
                ("estimated_unit_price", "Estimated unit price is required."),
            ]
        )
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
    if (
        not items
        and req.quantity is not None
        and req.unit_of_measure is not None
        and req.estimated_unit_price is not None
    ):
        line_total = round_money(Decimal(req.quantity) * req.estimated_unit_price)
        db.add(
            RequirementItem(
                requirement_id=req.id,
                line_number=1,
                description=req.title[:300],
                quantity=req.quantity,
                unit_of_measure=req.unit_of_measure,
                estimated_unit_price=req.estimated_unit_price,
                estimated_total=line_total,
            )
        )
        req.estimated_total = line_total
    else:
        req.estimated_total = _compute_estimated_total(req.quantity, req.estimated_unit_price)

    write_audit(
        db,
        actor_id=officer.id,
        action="REQUIREMENT_PUBLISHED",
        entity_type="REQUIREMENT",
        entity_id=req.id,
        details={"from_status": from_status, "to_status": target_status},
    )
    db.commit()
    db.refresh(req)
    return _build_detail_out(db, req, officer)


# --------------------------------- Used by routes: POST /api/v1/requirements/{requirement_id}/cancel (requirements.py) [ACTION]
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

    write_audit(
        db,
        actor_id=officer.id,
        action="REQUIREMENT_CANCELLED",
        entity_type="REQUIREMENT",
        entity_id=req.id,
        details={"from_status": from_status, "to_status": target_status},
    )
    db.commit()
    db.refresh(req)
    return _build_detail_out(db, req, officer)


# --------------------------------------------------------------------------- Invitations

# ---------------------------- Used by routes: POST /api/v1/requirements/{requirement_id}/invitations (requirements.py) [CREATE]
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

    if vendor.status not in {VendorStatus.ACTIVE.value, VendorStatus.APPROVED.value}:
        raise AppError(
            status_code=422,
            code="VENDOR_NOT_ELIGIBLE",
            message="Only ACTIVE/APPROVED vendors can be invited.",
            details=[{"field": "vendor_id", "message": "Vendor is not ACTIVE."}],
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

    write_audit(
        db,
        actor_id=officer.id,
        action="VENDOR_INVITED",
        entity_type="INVITATION",
        entity_id=inv.id,
        details={"requirement_id": req.id, "vendor_id": vendor.id},
    )
    notify_users(
        db,
        user_ids=get_vendor_user_ids(db, vendor.id),
        event_type="REQUIREMENT_INVITED",
        title="New Requirement Invitation",
        message=f"You have been invited to quote on requirement '{req.title}'.",
        entity_type="REQUIREMENT",
        entity_id=req.id,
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


# ------------------------ Used by routes: DELETE /api/v1/requirements/{requirement_id}/invitations/{invitation_id} (requirements.py) [DELETE]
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
