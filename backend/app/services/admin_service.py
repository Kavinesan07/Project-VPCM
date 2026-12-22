from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.security import hash_password
from app.dbmodel.enums import (
    PurchaseStatus,
    QuotationStatus,
    RequirementStatus,
    UserRole,
    VendorStatus,
)
from app.dbmodel.models import (
    AuditLog,
    Category,
    Invitation,
    Purchase,
    PurchaseOrder,
    Quotation,
    Requirement,
    User,
    Vendor,
)
from app.schemas.admin import (
    AdminUserCreateRequest,
    AdminUserPatchRequest,
    AuditLogOut,
    CategoryPatchRequest,
    DashboardOut,
)
from app.schemas.auth import UserOut


def list_users(
    db: Session,
    *,
    role: UserRole | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    stmt = select(User)
    count_stmt = select(func.count()).select_from(User)

    if role is not None:
        stmt = stmt.where(User.role == role.value)
        count_stmt = count_stmt.where(User.role == role.value)

    total = db.scalar(count_stmt) or 0
    rows = list(
        db.scalars(
            stmt.order_by(User.created_at.desc(), User.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [UserOut.model_validate(u) for u in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def create_internal_user(
    db: Session, admin: User, payload: AdminUserCreateRequest
) -> User:
    existing = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    if existing is not None:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Email is already registered.",
            details=[{"field": "email", "message": "Email must be unique."}],
        )

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        role=payload.role.value,
        is_active=payload.is_active,
        approval_limit=payload.approval_limit,
    )
    db.add(user)
    db.flush()

    db.add(
        AuditLog(
            actor_id=admin.id,
            action="USER_CREATED",
            entity_type="USER",
            entity_id=str(user.id),
            details={"email": user.email, "role": user.role},
        )
    )
    db.commit()
    db.refresh(user)
    return user


def update_user(
    db: Session, admin: User, user_id: int, payload: AdminUserPatchRequest
) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="User not found.")

    if "role" in payload.model_fields_set and payload.role is not None:
        if user.id == admin.id and payload.role.value != user.role:
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="You cannot change your own admin role.",
            )
        old_role = user.role
        new_role = payload.role.value
        if old_role != new_role:
            user.role = new_role
            if new_role == UserRole.APPROVER.value:
                if "approval_limit" not in payload.model_fields_set and user.approval_limit is None:
                    user.approval_limit = Decimal("50000.00")
            else:
                user.approval_limit = None
            db.add(
                AuditLog(
                    actor_id=admin.id,
                    action="USER_ROLE_CHANGED",
                    entity_type="USER",
                    entity_id=str(user.id),
                    details={"from_role": old_role, "to_role": new_role},
                )
            )

    if "is_active" in payload.model_fields_set and payload.is_active is not None:
        if user.id == admin.id and payload.is_active is False:
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="You cannot deactivate your own admin account.",
            )
        old_active = user.is_active
        user.is_active = payload.is_active
        if old_active != user.is_active:
            db.add(
                AuditLog(
                    actor_id=admin.id,
                    action="USER_STATUS_CHANGED",
                    entity_type="USER",
                    entity_id=str(user.id),
                    details={"from_active": old_active, "to_active": user.is_active},
                )
            )

    if "approval_limit" in payload.model_fields_set:
        if user.role != UserRole.APPROVER.value:
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Only APPROVER users can have an approval limit.",
                details=[{"field": "approval_limit", "message": "User is not an Approver."}],
            )
        old_limit = user.approval_limit
        user.approval_limit = payload.approval_limit
        if old_limit != user.approval_limit:
            db.add(
                AuditLog(
                    actor_id=admin.id,
                    action="APPROVAL_LIMIT_CHANGED",
                    entity_type="USER",
                    entity_id=str(user.id),
                    details={
                        "from_limit": str(old_limit) if old_limit is not None else None,
                        "to_limit": str(user.approval_limit) if user.approval_limit is not None else None,
                    },
                )
            )

    if "full_name" in payload.model_fields_set and payload.full_name is not None:
        user.full_name = payload.full_name

    db.commit()
    db.refresh(user)
    return user


def update_category(
    db: Session, admin: User, category_id: int, payload: CategoryPatchRequest
) -> Category:
    cat = db.get(Category, category_id)
    if cat is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Category not found.")

    cat.is_active = payload.is_active
    db.add(
        AuditLog(
            actor_id=admin.id,
            action="CATEGORY_UPDATED",
            entity_type="CATEGORY",
            entity_id=str(cat.id),
            details={"is_active": cat.is_active},
        )
    )
    db.commit()
    db.refresh(cat)
    return cat


def list_audit_logs(
    db: Session,
    *,
    action: str | None = None,
    entity_type: str | None = None,
    actor_id: int | None = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    stmt = select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.actor_id)
    count_stmt = select(func.count()).select_from(AuditLog)

    if action and action.strip():
        stmt = stmt.where(AuditLog.action == action.strip().upper())
        count_stmt = count_stmt.where(AuditLog.action == action.strip().upper())
    if entity_type and entity_type.strip():
        stmt = stmt.where(AuditLog.entity_type == entity_type.strip().upper())
        count_stmt = count_stmt.where(AuditLog.entity_type == entity_type.strip().upper())
    if actor_id is not None:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
        count_stmt = count_stmt.where(AuditLog.actor_id == actor_id)
    if from_date is not None:
        dt = from_date.replace(tzinfo=timezone.utc) if from_date.tzinfo is None else from_date
        stmt = stmt.where(AuditLog.created_at >= dt)
        count_stmt = count_stmt.where(AuditLog.created_at >= dt)
    if to_date is not None:
        dt = to_date.replace(tzinfo=timezone.utc) if to_date.tzinfo is None else to_date
        stmt = stmt.where(AuditLog.created_at <= dt)
        count_stmt = count_stmt.where(AuditLog.created_at <= dt)

    total = db.scalar(count_stmt) or 0
    rows = db.execute(
        stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [
        AuditLogOut(
            id=log.id,
            actor_id=log.actor_id,
            actor_email=email,
            action=log.action,
            entity_type=log.entity_type,
            entity_id=log.entity_id,
            details=log.details,
            created_at=log.created_at,
        )
        for log, email in rows
    ]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def get_dashboard(db: Session, user: User) -> DashboardOut:
    role = user.role
    counts: dict[str, int | str] = {}

    if role == UserRole.VENDOR.value:
        vendor = db.get(Vendor, user.vendor_id) if user.vendor_id else None
        counts["vendor_status"] = vendor.status if vendor else "UNKNOWN"
        if user.vendor_id:
            counts["invitations"] = (
                db.scalar(
                    select(func.count())
                    .select_from(Invitation)
                    .join(Requirement, Requirement.id == Invitation.requirement_id)
                    .where(
                        Invitation.vendor_id == user.vendor_id,
                        Requirement.status != RequirementStatus.DRAFT.value,
                    )
                )
                or 0
            )
            counts["draft_quotations"] = (
                db.scalar(
                    select(func.count())
                    .select_from(Quotation)
                    .where(
                        Quotation.vendor_id == user.vendor_id,
                        Quotation.status == QuotationStatus.DRAFT.value,
                    )
                )
                or 0
            )
            counts["submitted_quotations"] = (
                db.scalar(
                    select(func.count())
                    .select_from(Quotation)
                    .where(
                        Quotation.vendor_id == user.vendor_id,
                        Quotation.status == QuotationStatus.SUBMITTED.value,
                    )
                )
                or 0
            )
            counts["purchase_orders"] = (
                db.scalar(
                    select(func.count())
                    .select_from(PurchaseOrder)
                    .where(PurchaseOrder.vendor_id == user.vendor_id)
                )
                or 0
            )

    elif role == UserRole.VERIFICATION_OFFICER.value:
        counts["submitted_queue"] = (
            db.scalar(
                select(func.count())
                .select_from(Vendor)
                .where(Vendor.status == VendorStatus.SUBMITTED.value)
            )
            or 0
        )
        counts["assigned_to_me"] = (
            db.scalar(
                select(func.count())
                .select_from(Vendor)
                .where(
                    Vendor.status == VendorStatus.UNDER_VERIFICATION.value,
                    Vendor.verifier_id == user.id,
                )
            )
            or 0
        )
        counts["needs_correction"] = (
            db.scalar(
                select(func.count())
                .select_from(Vendor)
                .where(Vendor.status == VendorStatus.NEEDS_CORRECTION.value)
            )
            or 0
        )
        counts["approved_vendors"] = (
            db.scalar(
                select(func.count())
                .select_from(Vendor)
                .where(Vendor.status == VendorStatus.APPROVED.value)
            )
            or 0
        )

    elif role == UserRole.PROCUREMENT_OFFICER.value:
        counts["draft_requirements"] = (
            db.scalar(
                select(func.count())
                .select_from(Requirement)
                .where(
                    Requirement.created_by == user.id,
                    Requirement.status == RequirementStatus.DRAFT.value,
                )
            )
            or 0
        )
        counts["open_published"] = (
            db.scalar(
                select(func.count())
                .select_from(Requirement)
                .where(
                    Requirement.created_by == user.id,
                    Requirement.status == RequirementStatus.PUBLISHED.value,
                )
            )
            or 0
        )
        counts["to_evaluate"] = (
            db.scalar(
                select(func.count())
                .select_from(Requirement)
                .where(
                    Requirement.created_by == user.id,
                    Requirement.status == RequirementStatus.UNDER_EVALUATION.value,
                )
            )
            or 0
        )
        counts["ready_for_po"] = (
            db.scalar(
                select(func.count())
                .select_from(Requirement)
                .where(
                    Requirement.created_by == user.id,
                    Requirement.status == RequirementStatus.APPROVED.value,
                )
            )
            or 0
        )
        counts["purchase_orders"] = (
            db.scalar(select(func.count()).select_from(PurchaseOrder)) or 0
        )

    elif role == UserRole.APPROVER.value:
        if user.approval_limit is not None:
            counts["waiting_approval"] = (
                db.scalar(
                    select(func.count())
                    .select_from(Purchase)
                    .where(
                        Purchase.status == PurchaseStatus.PENDING_APPROVAL.value,
                        Purchase.amount <= user.approval_limit,
                    )
                )
                or 0
            )
        else:
            counts["waiting_approval"] = 0
        counts["approved_purchases"] = (
            db.scalar(
                select(func.count())
                .select_from(Purchase)
                .where(Purchase.status == PurchaseStatus.APPROVED.value)
            )
            or 0
        )
        counts["purchase_orders"] = (
            db.scalar(select(func.count()).select_from(PurchaseOrder)) or 0
        )

    elif role == UserRole.ADMIN.value:
        counts["total_users"] = db.scalar(select(func.count()).select_from(User)) or 0
        counts["active_users"] = (
            db.scalar(select(func.count()).select_from(User).where(User.is_active == true()))
            or 0
        )
        counts["total_vendors"] = db.scalar(select(func.count()).select_from(Vendor)) or 0
        counts["total_requirements"] = (
            db.scalar(select(func.count()).select_from(Requirement)) or 0
        )
        counts["total_purchase_orders"] = (
            db.scalar(select(func.count()).select_from(PurchaseOrder)) or 0
        )
        counts["audit_logs"] = db.scalar(select(func.count()).select_from(AuditLog)) or 0

    return DashboardOut(role=role, counts=counts)
