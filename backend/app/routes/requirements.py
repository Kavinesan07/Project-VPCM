from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.permissions import require_roles
from app.database import get_db
from app.dbmodel.enums import RequirementStatus, UserRole
from app.dbmodel.models import User
from app.schemas.requirement import (
    CategoryCreateRequest,
    CategoryOut,
    InvitationCreateRequest,
    InvitationOut,
    PaginatedRequirementsOut,
    RequirementCancelRequest,
    RequirementCreateRequest,
    RequirementDetailOut,
    RequirementItemInput,
    RequirementItemOut,
    RequirementItemPatchRequest,
    RequirementPatchRequest,
    RequirementVersionOut,
)
from app.schemas.vendor import VersionCompareOut
from app.services import requirement_service

router = APIRouter(tags=["Requirements"])


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(
    include_inactive: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CategoryOut]:
    allow_inactive = include_inactive and current_user.role == UserRole.ADMIN.value
    cats = requirement_service.list_categories(db, include_inactive=allow_inactive)
    return [CategoryOut.model_validate(c) for c in cats]


@router.post(
    "/categories",
    response_model=CategoryOut,
    status_code=status.HTTP_201_CREATED,
)
def create_category(
    payload: CategoryCreateRequest,
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> CategoryOut:
    cat = requirement_service.create_category(db, current_user, payload)
    return CategoryOut.model_validate(cat)


@router.post(
    "/requirements",
    response_model=RequirementDetailOut,
    status_code=status.HTTP_201_CREATED,
)
def create_requirement(
    payload: RequirementCreateRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> RequirementDetailOut:
    return requirement_service.create_requirement(db, current_user, payload)


@router.get("/requirements", response_model=PaginatedRequirementsOut)
def list_requirements(
    status_filter: RequirementStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.EVALUATOR,
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> PaginatedRequirementsOut:
    result = requirement_service.list_requirements(
        db,
        current_user,
        status=status_filter,
        page=page,
        page_size=page_size,
    )
    return PaginatedRequirementsOut(**result)


@router.get("/requirements/{requirement_id}", response_model=RequirementDetailOut)
def get_requirement(
    requirement_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.EVALUATOR,
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> RequirementDetailOut:
    return requirement_service.get_requirement_detail(db, current_user, requirement_id)


@router.patch("/requirements/{requirement_id}", response_model=RequirementDetailOut)
def update_requirement(
    requirement_id: int,
    payload: RequirementPatchRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> RequirementDetailOut:
    return requirement_service.update_requirement_draft(
        db, current_user, requirement_id, payload
    )


@router.get("/requirements/{requirement_id}/items", response_model=list[RequirementItemOut])
def list_requirement_items(
    requirement_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.EVALUATOR,
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> list[RequirementItemOut]:
    return requirement_service.list_requirement_items(db, current_user, requirement_id)


@router.post(
    "/requirements/{requirement_id}/items",
    response_model=RequirementItemOut,
    status_code=status.HTTP_201_CREATED,
)
def add_requirement_item(
    requirement_id: int,
    payload: RequirementItemInput,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> RequirementItemOut:
    return requirement_service.add_requirement_item(db, current_user, requirement_id, payload)


@router.patch(
    "/requirements/{requirement_id}/items/{item_id}",
    response_model=RequirementItemOut,
)
def update_requirement_item(
    requirement_id: int,
    item_id: int,
    payload: RequirementItemPatchRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> RequirementItemOut:
    return requirement_service.update_requirement_item(
        db, current_user, requirement_id, item_id, payload
    )


@router.delete(
    "/requirements/{requirement_id}/items/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_requirement_item(
    requirement_id: int,
    item_id: int,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> Response:
    requirement_service.delete_requirement_item(db, current_user, requirement_id, item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/requirements/{requirement_id}/versions",
    response_model=list[RequirementVersionOut],
)
def list_requirement_versions(
    requirement_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.EVALUATOR,
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> list[RequirementVersionOut]:
    versions = requirement_service.list_requirement_versions(db, current_user, requirement_id)
    return [RequirementVersionOut.model_validate(v) for v in versions]


@router.get(
    "/requirements/{requirement_id}/versions/compare",
    response_model=VersionCompareOut,
)
def compare_requirement_versions(
    requirement_id: int,
    from_version: int = Query(..., alias="from", ge=1),
    to_version: int = Query(..., alias="to", ge=1),
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.EVALUATOR,
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> VersionCompareOut:
    return requirement_service.compare_requirement_versions(
        db, current_user, requirement_id, from_version, to_version
    )


@router.post(
    "/requirements/{requirement_id}/invitations",
    response_model=InvitationOut,
    status_code=status.HTTP_201_CREATED,
)
def invite_vendor(
    requirement_id: int,
    payload: InvitationCreateRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> InvitationOut:
    return requirement_service.invite_vendor(
        db, current_user, requirement_id, payload.vendor_id
    )


@router.delete(
    "/requirements/{requirement_id}/invitations/{invitation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_invitation(
    requirement_id: int,
    invitation_id: int,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> None:
    requirement_service.remove_invitation(db, current_user, requirement_id, invitation_id)


@router.post("/requirements/{requirement_id}/publish", response_model=RequirementDetailOut)
def publish_requirement(
    requirement_id: int,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> RequirementDetailOut:
    return requirement_service.publish_requirement(db, current_user, requirement_id)


@router.post("/requirements/{requirement_id}/cancel", response_model=RequirementDetailOut)
def cancel_requirement(
    requirement_id: int,
    payload: RequirementCancelRequest,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> RequirementDetailOut:
    return requirement_service.cancel_requirement(
        db, current_user, requirement_id, payload
    )
