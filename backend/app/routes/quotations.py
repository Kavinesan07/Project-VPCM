from fastapi import APIRouter, Body, Depends, File, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.permissions import require_roles
from app.database import get_db
from app.dbmodel.enums import UserRole
from app.dbmodel.models import User
from app.schemas.quotation import (
    QuotationCreateRequest,
    QuotationItemOut,
    QuotationItemPatchRequest,
    QuotationItemsReplaceRequest,
    QuotationOut,
    QuotationPatchRequest,
    QuotationReviseRequest,
    QuotationVersionOut,
    RequirementQuotationsResponse,
    VendorInvitationOut,
)
from app.schemas.requirement import RequirementDetailOut
from app.schemas.vendor import VersionCompareOut
from app.services import quotation_service

router = APIRouter(tags=["Quotations"])


# ------------------------ [READ] Route: GET /api/v1/invitations | Service: quotation_service.list_vendor_invitations | Schemas: VendorInvitationOut
@router.get("/invitations", response_model=list[VendorInvitationOut])
def list_my_invitations(
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> list[VendorInvitationOut]:
    return quotation_service.list_vendor_invitations(db, current_user)


# ------------------------ [CREATE] Route: POST /api/v1/invitations/{invitation_id}/quotation | Service: quotation_service.create_quotation_draft | Schemas: QuotationCreateRequest, QuotationOut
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


# ------------------------ [READ] Route: GET /api/v1/quotations/{quotation_id} | Service: quotation_service.get_quotation | Schemas: QuotationOut
@router.get("/quotations/{quotation_id}", response_model=QuotationOut)
def get_quotation(
    quotation_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.EVALUATOR,
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.AUDITOR,
        )
    ),
    db: Session = Depends(get_db),
) -> QuotationOut:
    return quotation_service.get_quotation(db, current_user, quotation_id)


# ------------------------ [READ] Route: GET /api/v1/quotations/{quotation_id}/items | Service: quotation_service.list_quotation_items | Schemas: QuotationItemOut
@router.get("/quotations/{quotation_id}/items", response_model=list[QuotationItemOut])
def list_quotation_items(
    quotation_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.EVALUATOR,
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.AUDITOR,
        )
    ),
    db: Session = Depends(get_db),
) -> list[QuotationItemOut]:
    return quotation_service.list_quotation_items(db, current_user, quotation_id)


# ------------------------ [UPDATE] Route: PUT /api/v1/quotations/{quotation_id}/items | Service: quotation_service.replace_quotation_items | Schemas: QuotationItemOut, QuotationItemsReplaceRequest
@router.put("/quotations/{quotation_id}/items", response_model=list[QuotationItemOut])
def replace_quotation_items(
    quotation_id: int,
    payload: QuotationItemsReplaceRequest,
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> list[QuotationItemOut]:
    return quotation_service.replace_quotation_items(db, current_user, quotation_id, payload)


# ------------------------ [UPDATE] Route: PATCH /api/v1/quotations/{quotation_id}/items/{item_id} | Service: quotation_service.update_quotation_item | Schemas: QuotationItemOut, QuotationItemPatchRequest
@router.patch("/quotations/{quotation_id}/items/{item_id}", response_model=QuotationItemOut)
def update_quotation_item(
    quotation_id: int,
    item_id: int,
    payload: QuotationItemPatchRequest,
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> QuotationItemOut:
    return quotation_service.update_quotation_item(
        db, current_user, quotation_id, item_id, payload
    )


# ------------------------ [UPDATE] Route: PATCH /api/v1/quotations/{quotation_id} | Service: quotation_service.update_quotation_draft | Schemas: QuotationOut, QuotationPatchRequest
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


# ------------------------ [CREATE] Route: POST /api/v1/quotations/{quotation_id}/file | Service: quotation_service.upload_quotation_supporting_file | Schemas: QuotationOut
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


# ------------------------ [READ] Route: GET /api/v1/quotations/{quotation_id}/file/download | Service: quotation_service.get_quotation_file_for_download
@router.get("/quotations/{quotation_id}/file/download")
def download_quotation_file(
    quotation_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.EVALUATOR,
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.AUDITOR,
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


# ------------------------ [ACTION] Route: POST /api/v1/quotations/{quotation_id}/submit | Service: quotation_service.submit_quotation | Schemas: QuotationOut
@router.post("/quotations/{quotation_id}/submit", response_model=QuotationOut)
def submit_quotation(
    quotation_id: int,
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> QuotationOut:
    return quotation_service.submit_quotation(db, current_user, quotation_id)


# ------------------------ [CREATE] Route: POST /api/v1/quotations/{quotation_id}/revise | Service: quotation_service.revise_quotation | Schemas: QuotationOut, QuotationReviseRequest
@router.post(
    "/quotations/{quotation_id}/revise",
    response_model=QuotationOut,
    status_code=status.HTTP_201_CREATED,
)
def revise_quotation(
    quotation_id: int,
    payload: QuotationReviseRequest | None = Body(default=None),
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> QuotationOut:
    return quotation_service.revise_quotation(db, current_user, quotation_id, payload)


# ------------------------ [READ] Route: GET /api/v1/quotations/{quotation_id}/versions | Service: quotation_service.list_quotation_versions | Schemas: QuotationVersionOut
@router.get(
    "/quotations/{quotation_id}/versions",
    response_model=list[QuotationVersionOut],
)
def list_quotation_versions(
    quotation_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.EVALUATOR,
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.AUDITOR,
        )
    ),
    db: Session = Depends(get_db),
) -> list[QuotationVersionOut]:
    versions = quotation_service.list_quotation_versions(db, current_user, quotation_id)
    return [QuotationVersionOut.model_validate(v) for v in versions]


# ------------------------ [READ] Route: GET /api/v1/quotations/{quotation_id}/versions/compare | Service: quotation_service.compare_quotation_versions | Schemas: VersionCompareOut
@router.get(
    "/quotations/{quotation_id}/versions/compare",
    response_model=VersionCompareOut,
)
def compare_quotation_versions(
    quotation_id: int,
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
        )
    ),
    db: Session = Depends(get_db),
) -> VersionCompareOut:
    return quotation_service.compare_quotation_versions(
        db, current_user, quotation_id, from_version, to_version
    )


# ------------------------ [READ] Route: GET /api/v1/requirements/{requirement_id}/quotations | Service: quotation_service.list_requirement_quotations | Schemas: RequirementQuotationsResponse
@router.get(
    "/requirements/{requirement_id}/quotations",
    response_model=RequirementQuotationsResponse,
)
def list_requirement_quotations(
    requirement_id: int,
    current_user: User = Depends(
        require_roles(UserRole.PROCUREMENT_OFFICER, UserRole.EVALUATOR, UserRole.AUDITOR)
    ),
    db: Session = Depends(get_db),
) -> RequirementQuotationsResponse:
    return quotation_service.list_requirement_quotations(db, current_user, requirement_id)


# ------------------------ [ACTION] Route: POST /api/v1/requirements/{requirement_id}/close-quotations | Service: quotation_service.close_quotations | Schemas: RequirementDetailOut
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
