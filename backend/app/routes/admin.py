from datetime import datetime

from app.core.dependencies import get_current_user
from app.core.permissions import require_roles
from app.core.rate_limit import limiter
from app.database import get_db
from app.dbmodel.enums import UserRole
from app.dbmodel.models import User
from app.schemas.admin import (
    AdminUserCreateRequest,
    AdminUserPatchRequest,
    ApprovalPolicyOut,
    ApprovalPolicyUpdateRequest,
    CategoryPatchRequest,
    DashboardOut,
    PaginatedAuditLogsOut,
    PaginatedUsersOut,
)
from app.schemas.auth import UserOut
from app.schemas.requirement import CategoryOut
from app.services import admin_service, compliance_service
from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

router = APIRouter(tags=["Admin, Audit & Dashboard"])


@router.get("/admin/users", response_model=PaginatedUsersOut)
def list_users(
    role: UserRole | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> PaginatedUsersOut:
    result = admin_service.list_users(db, role=role, page=page, page_size=page_size)
    return PaginatedUsersOut(**result)


@router.post(
    "/admin/users",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
)
def create_internal_user(
    payload: AdminUserCreateRequest,
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> UserOut:
    return admin_service.create_internal_user(db, current_user, payload)


@router.patch("/admin/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    payload: AdminUserPatchRequest,
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> UserOut:
    return admin_service.update_user(db, current_user, user_id, payload)


@router.patch("/categories/{category_id}", response_model=CategoryOut)
def update_category(
    category_id: int,
    payload: CategoryPatchRequest,
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> CategoryOut:
    cat = admin_service.update_category(db, current_user, category_id, payload)
    return CategoryOut.model_validate(cat)


@router.get("/admin/approval-policy", response_model=ApprovalPolicyOut)
def get_approval_policy(
    _: User = Depends(require_roles(UserRole.ADMIN, UserRole.AUDITOR)),
    db: Session = Depends(get_db),
) -> ApprovalPolicyOut:
    policy = admin_service.get_current_approval_policy(db)
    return ApprovalPolicyOut.model_validate(policy)


@router.put("/admin/approval-policy", response_model=ApprovalPolicyOut)
def update_approval_policy(
    payload: ApprovalPolicyUpdateRequest,
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> ApprovalPolicyOut:
    policy = admin_service.update_approval_policy(db, current_user, payload)
    return ApprovalPolicyOut.model_validate(policy)


@router.post("/admin/jobs/compliance-check")
def trigger_compliance_job(
    _: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    return compliance_service.run_compliance_check(db)


@router.get("/audit-logs", response_model=PaginatedAuditLogsOut)
def list_audit_logs(
    action: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    actor_id: int | None = Query(default=None),
    request_id: str | None = Query(default=None),
    from_date: datetime | None = Query(default=None),
    to_date: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _: User = Depends(require_roles(UserRole.AUDITOR)),
    db: Session = Depends(get_db),
) -> PaginatedAuditLogsOut:
    result = admin_service.list_audit_logs(
        db,
        action=action,
        entity_type=entity_type,
        actor_id=actor_id,
        request_id=request_id,
        from_date=from_date,
        to_date=to_date,
        page=page,
        page_size=page_size,
    )
    return PaginatedAuditLogsOut(**result)


@router.get("/audit-logs/export")
@limiter.limit("5/hour")
def export_audit_logs(
    request: Request,
    from_date: datetime = Query(..., alias="from"),
    to_date: datetime = Query(..., alias="to"),
    action: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    current_user: User = Depends(require_roles(UserRole.AUDITOR)),
    db: Session = Depends(get_db),
) -> Response:
    csv_text = admin_service.export_audit_logs_csv(
        db,
        current_user,
        from_date=from_date,
        to_date=to_date,
        action=action,
        entity_type=entity_type,
    )
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="audit_logs.csv"'},
    )


@router.get("/dashboard", response_model=DashboardOut)
def get_dashboard(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DashboardOut:
    return admin_service.get_dashboard(db, current_user)
