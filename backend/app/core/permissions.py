from collections.abc import Callable

from fastapi import Depends

from app.core.dependencies import get_current_user
from app.core.exceptions import AppError
from app.dbmodel.enums import UserRole
from app.dbmodel.models import User


def require_roles(*allowed_roles: UserRole | str) -> Callable[[User], User]:
    allowed = {r.value if isinstance(r, UserRole) else r for r in allowed_roles}

    def role_dependency(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed:
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="You do not have permission to perform this action.",
            )
        return current_user

    return role_dependency
