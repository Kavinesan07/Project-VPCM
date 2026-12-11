from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.permissions import require_roles
from app.database import get_db
from app.dbmodel.enums import DocumentType, UserRole, VendorStatus
from app.dbmodel.models import User
from app.schemas.vendor import (
    DocumentDecisionRequest,
    PaginatedVendorsOut,
    VendorDocumentOut,
    VendorOut,
    VendorPatchRequest,
    VendorVersionOut,
    VerificationApproveRequest,
    VerificationCommentRequest,
)
from app.services import vendor_service

router = APIRouter(tags=["Vendors"])


@router.get("/vendors/me", response_model=VendorOut)
def get_my_vendor(
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.get_own_vendor_profile(db, current_user)


@router.patch("/vendors/me", response_model=VendorOut)
def update_my_vendor(
    payload: VendorPatchRequest,
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.update_own_vendor_profile(db, current_user, payload)


@router.post(
    "/vendors/me/documents",
    response_model=VendorDocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_my_document(
    document_type: DocumentType = Form(...),
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> VendorDocumentOut:
    content = await file.read()
    doc = vendor_service.upload_vendor_document(
        db,
        current_user,
        document_type=document_type,
        original_filename=file.filename or "",
        content=content,
    )
    return VendorDocumentOut.model_validate(doc)


@router.post("/vendors/me/submit", response_model=VendorOut)
def submit_my_vendor(
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.submit_own_vendor_profile(db, current_user)


@router.get("/vendors", response_model=PaginatedVendorsOut)
def list_vendors(
    status_filter: VendorStatus | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(
        require_roles(
            UserRole.VERIFICATION_OFFICER,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> PaginatedVendorsOut:
    result = vendor_service.list_vendors(
        db,
        current_user,
        status=status_filter,
        search=search,
        page=page,
        page_size=page_size,
    )
    return PaginatedVendorsOut(**result)


@router.get("/vendors/{vendor_id}", response_model=VendorOut)
def get_vendor_detail(
    vendor_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.VERIFICATION_OFFICER,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.get_vendor_detail(db, current_user, vendor_id)


@router.get("/vendors/{vendor_id}/versions", response_model=list[VendorVersionOut])
def get_vendor_versions(
    vendor_id: int,
    current_user: User = Depends(
        require_roles(UserRole.VENDOR, UserRole.VERIFICATION_OFFICER, UserRole.ADMIN)
    ),
    db: Session = Depends(get_db),
) -> list[VendorVersionOut]:
    versions = vendor_service.list_vendor_versions(db, current_user, vendor_id)
    return [VendorVersionOut.model_validate(v) for v in versions]


@router.get("/documents/{doc_id}/download")
def download_document(
    doc_id: int,
    current_user: User = Depends(
        require_roles(UserRole.VENDOR, UserRole.VERIFICATION_OFFICER)
    ),
    db: Session = Depends(get_db),
) -> Response:
    doc, content = vendor_service.get_document_for_download(db, current_user, doc_id)
    return Response(
        content=content,
        media_type=doc.content_type,
        headers={"Content-Disposition": f'attachment; filename="{doc.original_filename}"'},
    )


@router.post("/vendors/{vendor_id}/start-verification", response_model=VendorOut)
def start_verification(
    vendor_id: int,
    current_user: User = Depends(require_roles(UserRole.VERIFICATION_OFFICER)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.start_verification(db, current_user, vendor_id)


@router.post(
    "/vendors/{vendor_id}/documents/{doc_id}/decision",
    response_model=VendorDocumentOut,
)
def decide_document(
    vendor_id: int,
    doc_id: int,
    payload: DocumentDecisionRequest,
    current_user: User = Depends(require_roles(UserRole.VERIFICATION_OFFICER)),
    db: Session = Depends(get_db),
) -> VendorDocumentOut:
    doc = vendor_service.decide_document(db, current_user, vendor_id, doc_id, payload)
    return VendorDocumentOut.model_validate(doc)


@router.post("/vendors/{vendor_id}/return", response_model=VendorOut)
def return_vendor(
    vendor_id: int,
    payload: VerificationCommentRequest,
    current_user: User = Depends(require_roles(UserRole.VERIFICATION_OFFICER)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.return_vendor(db, current_user, vendor_id, payload)


@router.post("/vendors/{vendor_id}/approve", response_model=VendorOut)
def approve_vendor(
    vendor_id: int,
    payload: VerificationApproveRequest | None = None,
    current_user: User = Depends(require_roles(UserRole.VERIFICATION_OFFICER)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.approve_vendor(db, current_user, vendor_id, payload)


@router.post("/vendors/{vendor_id}/reject", response_model=VendorOut)
def reject_vendor(
    vendor_id: int,
    payload: VerificationCommentRequest,
    current_user: User = Depends(require_roles(UserRole.VERIFICATION_OFFICER)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.reject_vendor(db, current_user, vendor_id, payload)
