from collections.abc import Callable

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.exceptions import AppError
from app.core.rbac import get_user_permissions, get_user_role_names
from app.core.request_context import get_request_context
from app.database import get_db
from app.dbmodel.enums import UserRole
from app.dbmodel.models import AuditLog, User


# ------------------------ Core (Writes AUDIT entry when role/permission guard fails) || Used by: permissions.py:require_permissions, permissions.py:require_roles
def _log_permission_denied(
    db: Session,
    request: Request,
    current_user: User,
    *,
    required: list[str],
    reason: str = "FORBIDDEN",
) -> None:
    ctx = get_request_context()
    db.add(
        AuditLog(
            actor_id=current_user.id,
            action="PERMISSION_DENIED",
            entity_type="ROUTE",
            entity_id=None,
            details={
                "path": request.url.path,
                "method": request.method,
                "role": current_user.role,
                "required": required,
                "reason": reason,
            },
            request_id=ctx["request_id"],
            ip_address=ctx["ip_address"],
            user_agent=ctx["user_agent"],
        )
    )
    db.commit()


# ------------------------ Core (FastAPI role-guard dependency for endpoints) || Used by: routes/admin.py, routes/purchases.py, routes/quotations.py, routes/requirements.py (+more)
def require_roles(*allowed_roles: UserRole | str) -> Callable[..., User]:
    allowed = {r.value if isinstance(r, UserRole) else r for r in allowed_roles}

    def role_dependency(
        request: Request,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        user_roles = get_user_role_names(db, current_user)
        if not (user_roles & allowed):
            _log_permission_denied(
                db, request, current_user, required=sorted(allowed)
            )
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="You do not have permission to perform this action.",
            )
        return current_user

    return role_dependency


# ----------------------------------------- Core (FastAPI fine-grained permission-guard dependency) || Used by: routes/vendors.py
def require_permissions(*required_perms: str) -> Callable[..., User]:
    needed = set(required_perms)

    def perm_dependency(
        request: Request,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        user_perms = get_user_permissions(db, current_user)
        if not needed.issubset(user_perms):
            _log_permission_denied(
                db, request, current_user, required=sorted(needed)
            )
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="You do not have permission to perform this action.",
            )
        return current_user

    return perm_dependency


# ----------------------------- Core (Raises 403 Separation-of-Duties violation error) || Used by: services/compliance_service.py
def raise_sod_error(message: str) -> None:
    raise AppError(status_code=403, code="SEPARATION_OF_DUTY", message=message)
