import csv
import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.rbac import (
    ensure_rbac_seeded,
    get_user_role_names,
    sync_user_roles,
)
from app.core.security import hash_password
from app.dbmodel.enums import (
    PurchaseOrderStatus,
    PurchaseStatus,
    QuotationStatus,
    RequirementStatus,
    UserRole,
    VendorStatus,
)
from app.dbmodel.models import (
    ApprovalPolicy,
    AuditLog,
    Category,
    Invitation,
    Purchase,
    PurchaseOrder,
    Quotation,
    Requirement,
    User,
    Vendor,
    VendorDocument,
)
from app.schemas.admin import (
    AdminUserCreateRequest,
    AdminUserPatchRequest,
    ApprovalPolicyUpdateRequest,
    AuditLogOut,
    CategoryPatchRequest,
    DashboardOut,
)
from app.schemas.auth import UserOut
from app.services.audit_helper import write_audit
from app.services.auth_service import build_user_out


# -------------------------------------------------------------------- Used by routes: GET /api/v1/admin/users (admin.py) [READ]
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
        "items": [build_user_out(db, u) for u in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


# ----------------------------------------------------------------- Used by routes: POST /api/v1/admin/users (admin.py) [CREATE]
def create_internal_user(
    db: Session, admin: User, payload: AdminUserCreateRequest
) -> UserOut:
    existing = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    if existing is not None:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Email is already registered.",
            details=[{"field": "email", "message": "Email must be unique."}],
        )

    roles_list = [r.value for r in (payload.roles or [payload.role])]
    if UserRole.VENDOR.value in roles_list:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Vendor role cannot be assigned to internal users.",
        )

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        role=roles_list[0],
        is_active=payload.is_active,
        must_change_password=payload.must_change_password,
        email_verified=True,
        approval_limit=payload.approval_limit,
    )
    db.add(user)
    db.flush()
    assigned = sync_user_roles(db, user, roles_list)

    write_audit(
        db,
        actor_id=admin.id,
        action="USER_CREATED",
        entity_type="USER",
        entity_id=user.id,
        details={"email": user.email, "roles": assigned},
    )
    db.commit()
    db.refresh(user)
    return build_user_out(db, user)


# ------------------------------------------------------ Used by routes: PATCH /api/v1/admin/users/{user_id} (admin.py) [UPDATE]
def update_user(
    db: Session, admin: User, user_id: int, payload: AdminUserPatchRequest
) -> UserOut:
    user = db.get(User, user_id)
    if user is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="User not found.")

    if user.id == admin.id:
        if "is_active" in payload.model_fields_set and payload.is_active is False:
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="You cannot deactivate your own admin account.",
            )
        if "roles" in payload.model_fields_set or (
            "role" in payload.model_fields_set
            and payload.role is not None
            and payload.role.value != user.role
        ):
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="You cannot change your own roles.",
            )
        if "approval_limit" in payload.model_fields_set:
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="You cannot change your own approval limit.",
            )

    if "is_active" in payload.model_fields_set and payload.is_active is not None:
        old_active = user.is_active
        user.is_active = payload.is_active
        if old_active != user.is_active:
            write_audit(
                db,
                actor_id=admin.id,
                action="USER_STATUS_CHANGED",
                entity_type="USER",
                entity_id=user.id,
                details={"from_active": old_active, "to_active": user.is_active},
            )

    requested_roles: list[str] | None = None
    if "roles" in payload.model_fields_set and payload.roles is not None:
        requested_roles = [r.value for r in payload.roles]
        if not requested_roles or UserRole.VENDOR.value in requested_roles:
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Provide 1+ non-vendor roles.",
            )
    elif "role" in payload.model_fields_set and payload.role is not None:
        requested_roles = [payload.role.value]

    if requested_roles is not None:
        old_role = user.role
        old_roles = get_user_role_names(db, user)
        sync_user_roles(db, user, requested_roles)
        if set(requested_roles) & {
            UserRole.APPROVER.value,
            UserRole.SENIOR_FINANCE_APPROVER.value,
        }:
            if "approval_limit" not in payload.model_fields_set and user.approval_limit is None:
                user.approval_limit = Decimal("50000.00")
        else:
            user.approval_limit = None
        if old_role != user.role:
            write_audit(
                db,
                actor_id=admin.id,
                action="USER_ROLE_CHANGED",
                entity_type="USER",
                entity_id=user.id,
                details={"from_role": old_role, "to_role": user.role},
            )
        added = sorted(set(requested_roles) - old_roles)
        removed = sorted(old_roles - set(requested_roles))
        if added:
            write_audit(
                db,
                actor_id=admin.id,
                action="ROLE_ASSIGNED",
                entity_type="USER",
                entity_id=user.id,
                details={"roles": added},
            )
        if removed:
            write_audit(
                db,
                actor_id=admin.id,
                action="ROLE_REVOKED",
                entity_type="USER",
                entity_id=user.id,
                details={"roles": removed},
            )

    if "approval_limit" in payload.model_fields_set:
        user_roles = get_user_role_names(db, user)
        if not (user_roles & {UserRole.APPROVER.value, UserRole.SENIOR_FINANCE_APPROVER.value}):
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Only APPROVER users can have an approval limit.",
                details=[{"field": "approval_limit", "message": "User is not an Approver."}],
            )
        old_limit = user.approval_limit
        user.approval_limit = payload.approval_limit
        if old_limit != user.approval_limit:
            write_audit(
                db,
                actor_id=admin.id,
                action="APPROVAL_LIMIT_CHANGED",
                entity_type="USER",
                entity_id=user.id,
                details={
                    "from_limit": str(old_limit) if old_limit is not None else None,
                    "to_limit": str(user.approval_limit) if user.approval_limit is not None else None,
                },
            )

    if "must_change_password" in payload.model_fields_set and payload.must_change_password is not None:
        user.must_change_password = payload.must_change_password

    if "full_name" in payload.model_fields_set and payload.full_name is not None:
        user.full_name = payload.full_name

    db.commit()
    db.refresh(user)
    return build_user_out(db, user)


# --------------------------------------------------- Used by routes: PATCH /api/v1/categories/{category_id} (admin.py) [UPDATE]
def update_category(
    db: Session, admin: User, category_id: int, payload: CategoryPatchRequest
) -> Category:
    cat = db.get(Category, category_id)
    if cat is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Category not found.")

    details: dict[str, Any] = {}
    if payload.is_active is not None:
        cat.is_active = payload.is_active
        details["is_active"] = cat.is_active
    if payload.over_delivery_tolerance_pct is not None:
        cat.over_delivery_tolerance_pct = payload.over_delivery_tolerance_pct
        details["over_delivery_tolerance_pct"] = str(cat.over_delivery_tolerance_pct)

    write_audit(
        db,
        actor_id=admin.id,
        action="CATEGORY_UPDATED",
        entity_type="CATEGORY",
        entity_id=cat.id,
        details=details,
    )
    db.commit()
    db.refresh(cat)
    return cat


# ---------------------------------------------------------- Used by routes: GET /api/v1/admin/approval-policy (admin.py) [READ]
def get_current_approval_policy(db: Session) -> ApprovalPolicy:
    ensure_rbac_seeded(db)
    policy = db.scalar(select(ApprovalPolicy).order_by(ApprovalPolicy.version.desc()))
    assert policy is not None
    return policy


# -------------------------------------------------------- Used by routes: PUT /api/v1/admin/approval-policy (admin.py) [UPDATE]
def update_approval_policy(
    db: Session, admin: User, payload: ApprovalPolicyUpdateRequest
) -> ApprovalPolicy:
    current = get_current_approval_policy(db)
    serialized = [
        {
            "max_amount": str(b.max_amount) if b.max_amount is not None else None,
            "required_approvals": b.required_approvals,
            "requires_senior_finance": b.requires_senior_finance,
        }
        for b in payload.bands
    ]
    new_policy = ApprovalPolicy(
        version=current.version + 1,
        bands=serialized,
        updated_by=admin.id,
    )
    db.add(new_policy)
    db.flush()
    write_audit(
        db,
        actor_id=admin.id,
        action="APPROVAL_POLICY_UPDATED",
        entity_type="APPROVAL_POLICY",
        entity_id=new_policy.id,
        details={"version": new_policy.version, "bands": serialized},
    )
    db.commit()
    db.refresh(new_policy)
    return new_policy


# ---------------------------------------------------------- Internal helper (_escape_csv_cell) | Used by: export_audit_logs_csv
def _escape_csv_cell(val: Any) -> str:
    text = "" if val is None else str(val)
    if text and text[0] in ("=", "+", "-", "@"):
        return f"'{text}"
    return text


# --------------------------------------------------------------------- Used by routes: GET /api/v1/audit-logs (admin.py) [READ]
def list_audit_logs(
    db: Session,
    *,
    action: str | None = None,
    entity_type: str | None = None,
    actor_id: int | None = None,
    request_id: str | None = None,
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
    if request_id and request_id.strip():
        stmt = stmt.where(AuditLog.request_id == request_id.strip())
        count_stmt = count_stmt.where(AuditLog.request_id == request_id.strip())
    if from_date is not None:
        dt = from_date.replace(tzinfo=UTC) if from_date.tzinfo is None else from_date
        stmt = stmt.where(AuditLog.created_at >= dt)
        count_stmt = count_stmt.where(AuditLog.created_at >= dt)
    if to_date is not None:
        dt = to_date.replace(tzinfo=UTC) if to_date.tzinfo is None else to_date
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
            request_id=log.request_id,
            ip_address=log.ip_address,
            user_agent=log.user_agent,
            created_at=log.created_at,
        )
        for log, email in rows
    ]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


# -------------------------------------------------------------- Used by routes: GET /api/v1/audit-logs/export (admin.py) [READ]
def export_audit_logs_csv(
    db: Session,
    auditor: User,
    *,
    from_date: datetime,
    to_date: datetime,
    action: str | None = None,
    entity_type: str | None = None,
) -> str:
    start = from_date.replace(tzinfo=UTC) if from_date.tzinfo is None else from_date.astimezone(UTC)
    end = to_date.replace(tzinfo=UTC) if to_date.tzinfo is None else to_date.astimezone(UTC)
    if end < start or (end - start) > timedelta(days=90):
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Audit export date range must be between 0 and 90 days.",
        )

    stmt = (
        select(AuditLog, User.email)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(AuditLog.created_at >= start, AuditLog.created_at <= end)
    )
    if action and action.strip():
        stmt = stmt.where(AuditLog.action == action.strip().upper())
    if entity_type and entity_type.strip():
        stmt = stmt.where(AuditLog.entity_type == entity_type.strip().upper())

    rows = db.execute(
        stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(50000)
    ).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["id", "created_at", "actor_email", "action", "entity_type", "entity_id", "request_id", "details"]
    )
    for log, email in rows:
        writer.writerow(
            [
                log.id,
                log.created_at.isoformat(),
                _escape_csv_cell(email),
                _escape_csv_cell(log.action),
                _escape_csv_cell(log.entity_type),
                _escape_csv_cell(log.entity_id),
                _escape_csv_cell(log.request_id),
                _escape_csv_cell(log.details),
            ]
        )

    write_audit(
        db,
        actor_id=auditor.id,
        action="AUDIT_EXPORTED",
        entity_type="AUDIT_LOG",
        details={"rows": len(rows), "from": start.isoformat(), "to": end.isoformat()},
    )
    db.commit()
    return buf.getvalue()


# ---------------------------------------------------------------------- Used by routes: GET /api/v1/dashboard (admin.py) [READ]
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
                .where(Vendor.status.in_([VendorStatus.ACTIVE.value, VendorStatus.APPROVED.value]))
            )
            or 0
        )

    elif role == UserRole.COMPLIANCE_MANAGER.value:
        today = datetime.now(UTC).date()
        warn_cutoff = today + timedelta(days=30)
        counts["pending_decisions"] = (
            db.scalar(
                select(func.count())
                .select_from(Vendor)
                .where(Vendor.status == VendorStatus.PENDING_COMPLIANCE_DECISION.value)
            )
            or 0
        )
        counts["restricted_vendors"] = (
            db.scalar(
                select(func.count())
                .select_from(Vendor)
                .where(Vendor.status == VendorStatus.RESTRICTED.value)
            )
            or 0
        )
        counts["suspended_vendors"] = (
            db.scalar(
                select(func.count())
                .select_from(Vendor)
                .where(Vendor.status == VendorStatus.SUSPENDED.value)
            )
            or 0
        )
        counts["expiring_within_30d"] = (
            db.scalar(
                select(func.count())
                .select_from(VendorDocument)
                .where(
                    VendorDocument.is_current == true(),
                    VendorDocument.expires_on.is_not(None),
                    VendorDocument.expires_on <= warn_cutoff,
                )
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

    elif role in (UserRole.APPROVER.value, UserRole.SENIOR_FINANCE_APPROVER.value):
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

    elif role == UserRole.RECEIVING_OFFICER.value:
        counts["assigned_pos"] = (
            db.scalar(
                select(func.count())
                .select_from(PurchaseOrder)
                .where(
                    PurchaseOrder.receiving_officer_id == user.id,
                    PurchaseOrder.status.in_(
                        [
                            PurchaseOrderStatus.ACKNOWLEDGED.value,
                            PurchaseOrderStatus.PARTIALLY_RECEIVED.value,
                        ]
                    ),
                )
            )
            or 0
        )
        counts["total_assigned_pos"] = (
            db.scalar(
                select(func.count())
                .select_from(PurchaseOrder)
                .where(PurchaseOrder.receiving_officer_id == user.id)
            )
            or 0
        )

    elif role == UserRole.AUDITOR.value:
        counts["audit_logs"] = db.scalar(select(func.count()).select_from(AuditLog)) or 0
        counts["total_vendors"] = db.scalar(select(func.count()).select_from(Vendor)) or 0
        counts["total_purchase_orders"] = (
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

    return DashboardOut(role=role, counts=counts)
