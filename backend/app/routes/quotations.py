from fastapi import APIRouter, Depends, File, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.permissions import require_roles
from app.database import get_db
from app.dbmodel.enums import UserRole
from app.dbmodel.models import User
from app.schemas.quotation import (
    QuotationCreateRequest,
    QuotationOut,
    QuotationPatchRequest,
    RequirementQuotationsResponse,
    VendorInvitationOut,
)
from app.schemas.requirement import RequirementDetailOut
from app.services import quotation_service

router = APIRouter(tags=["Quotations"])


@router.get("/invitations", response_model=list[VendorInvitationOut])
def list_my_invitations(
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> list[VendorInvitationOut]:
    return quotation_service.list_vendor_invitations(db, current_user)


@router.post(
    "/invitations/{invitation_id}/quotation",
    response_model=QuotationOut,
    status_code=status.HTTP_201_CREATED,
)
def create_quotation_draft(
    invitation_id: int,
    payload: QuotationCreateRequest,
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> QuotationOut:
    return quotation_service.create_quotation_draft(
        db, current_user, invitation_id, payload
    )


@router.get("/quotations/{quotation_id}", response_model=QuotationOut)
def get_quotation(
    quotation_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.APPROVER,
        )
    ),
    db: Session = Depends(get_db),
) -> QuotationOut:
    return quotation_service.get_quotation(db, current_user, quotation_id)


@router.patch("/quotations/{quotation_id}", response_model=QuotationOut)
def update_quotation(
    quotation_id: int,
    payload: QuotationPatchRequest,
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> QuotationOut:
    return quotation_service.update_quotation_draft(
        db, current_user, quotation_id, payload
    )


@router.post("/quotations/{quotation_id}/file", response_model=QuotationOut)
async def upload_quotation_file(
    quotation_id: int,
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> QuotationOut:
    content = await file.read()
    return quotation_service.upload_quotation_supporting_file(
        db, current_user, quotation_id, file.filename or "", content
    )


@router.get("/quotations/{quotation_id}/file/download")
def download_quotation_file(
    quotation_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.APPROVER,
        )
    ),
    db: Session = Depends(get_db),
) -> Response:
    q, content = quotation_service.get_quotation_file_for_download(
        db, current_user, quotation_id
    )
    filename = q.supporting_original_filename or "supporting_file"
    media_type = q.supporting_content_type or "application/octet-stream"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/quotations/{quotation_id}/submit", response_model=QuotationOut)
def submit_quotation(
    quotation_id: int,
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> QuotationOut:
    return quotation_service.submit_quotation(db, current_user, quotation_id)


@router.get(
    "/requirements/{requirement_id}/quotations",
    response_model=RequirementQuotationsResponse,
)
def list_requirement_quotations(
    requirement_id: int,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> RequirementQuotationsResponse:
    return quotation_service.list_requirement_quotations(db, current_user, requirement_id)


@router.post(
    "/requirements/{requirement_id}/close-quotations",
    response_model=RequirementDetailOut,
)
def close_quotations(
    requirement_id: int,
    current_user: User = Depends(require_roles(UserRole.PROCUREMENT_OFFICER)),
    db: Session = Depends(get_db),
) -> RequirementDetailOut:
    return quotation_service.close_quotations(db, current_user, requirement_id)
