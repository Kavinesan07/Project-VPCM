from datetime import date

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.core.permissions import require_permissions, require_roles
from app.core.rate_limit import limiter
from app.database import get_db
from app.dbmodel.enums import DocumentType, UserRole, VendorStatus
from app.dbmodel.models import User
from app.schemas.purchase import VendorScorecardOut
from app.schemas.vendor import (
    ComplianceFinalDecisionRequest,
    ComplianceRecommendRequest,
    DocumentDecisionRequest,
    PaginatedVendorsOut,
    UnmaskedBankDetailsOut,
    VendorChangeDecisionRequest,
    VendorChangeRequestCreate,
    VendorChangeRequestOut,
    VendorDocumentOut,
    VendorMemberInviteOut,
    VendorMemberInviteRequest,
    VendorMemberOut,
    VendorOut,
    VendorPatchRequest,
    VendorStatusReasonRequest,
    VendorVersionOut,
    VerificationApproveRequest,
    VerificationCommentRequest,
    VersionCompareOut,
)
from app.services import compliance_service, receiving_service, vendor_service

router = APIRouter(tags=["Vendors"])


# ------------------------ [READ] Route: GET /api/v1/vendors/me | Service: vendor_service.get_own_vendor_profile | Schemas: VendorOut
@router.get("/vendors/me", response_model=VendorOut)
def get_my_vendor(
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.get_own_vendor_profile(db, current_user)


# ------------------------ [UPDATE] Route: PATCH /api/v1/vendors/me | Service: vendor_service.update_own_vendor_profile | Schemas: VendorOut, VendorPatchRequest
@router.patch("/vendors/me", response_model=VendorOut)
def update_my_vendor(
    payload: VendorPatchRequest,
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.update_own_vendor_profile(db, current_user, payload)


# ------------------------ [CREATE] Route: POST /api/v1/vendors/me/documents | Service: vendor_service.upload_vendor_document | Schemas: VendorDocumentOut
@router.post(
    "/vendors/me/documents",
    response_model=VendorDocumentOut,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("20/hour")
async def upload_my_document(
    request: Request,
    document_type: DocumentType = Form(...),
    file: UploadFile = File(...),
    expires_on: date | None = Form(default=None),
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
        expires_on=expires_on,
    )
    return VendorDocumentOut.model_validate(doc)


# ------------------------ [ACTION] Route: POST /api/v1/vendors/me/submit | Service: vendor_service.submit_own_vendor_profile | Schemas: VendorOut
@router.post("/vendors/me/submit", response_model=VendorOut)
def submit_my_vendor(
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.submit_own_vendor_profile(db, current_user)


# ------------------------ [READ] Route: GET /api/v1/vendors/me/members | Service: compliance_service.list_vendor_members | Schemas: VendorMemberOut
@router.get("/vendors/me/members", response_model=list[VendorMemberOut])
def list_my_members(
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> list[VendorMemberOut]:
    return compliance_service.list_vendor_members(db, current_user)


# ------------------------ [CREATE] Route: POST /api/v1/vendors/me/members | Service: compliance_service.invite_vendor_member | Schemas: VendorMemberInviteOut, VendorMemberInviteRequest
@router.post(
    "/vendors/me/members",
    response_model=VendorMemberInviteOut,
    status_code=status.HTTP_201_CREATED,
)
def invite_my_member(
    payload: VendorMemberInviteRequest,
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> VendorMemberInviteOut:
    return compliance_service.invite_vendor_member(db, current_user, payload)


# ------------------------ [DELETE] Route: DELETE /api/v1/vendors/me/members/{member_id} | Service: compliance_service.remove_vendor_member
@router.delete(
    "/vendors/me/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_my_member(
    member_id: int,
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> Response:
    compliance_service.remove_vendor_member(db, current_user, member_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------ [CREATE] Route: POST /api/v1/vendors/me/change-requests | Service: compliance_service.create_change_request | Schemas: VendorChangeRequestCreate, VendorChangeRequestOut
@router.post(
    "/vendors/me/change-requests",
    response_model=VendorChangeRequestOut,
    status_code=status.HTTP_201_CREATED,
)
def create_my_change_request(
    payload: VendorChangeRequestCreate,
    current_user: User = Depends(require_roles(UserRole.VENDOR)),
    db: Session = Depends(get_db),
) -> VendorChangeRequestOut:
    req = compliance_service.create_change_request(db, current_user, payload)
    return VendorChangeRequestOut.model_validate(req)


# ------------------------ [READ] Route: GET /api/v1/vendors/change-requests | Service: compliance_service.list_change_requests | Schemas: VendorChangeRequestOut
@router.get("/vendors/change-requests", response_model=list[VendorChangeRequestOut])
def list_change_requests(
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.VERIFICATION_OFFICER,
            UserRole.COMPLIANCE_MANAGER,
            UserRole.AUDITOR,
        )
    ),
    db: Session = Depends(get_db),
) -> list[VendorChangeRequestOut]:
    rows = compliance_service.list_change_requests(db, current_user)
    return [VendorChangeRequestOut.model_validate(r) for r in rows]


# ------------------------ [ACTION] Route: POST /api/v1/vendors/change-requests/{request_id}/verify | Service: compliance_service.verify_change_request | Schemas: VendorChangeDecisionRequest, VendorChangeRequestOut
@router.post(
    "/vendors/change-requests/{request_id}/verify",
    response_model=VendorChangeRequestOut,
)
def verify_change_request(
    request_id: int,
    payload: VendorChangeDecisionRequest,
    current_user: User = Depends(require_roles(UserRole.VERIFICATION_OFFICER)),
    db: Session = Depends(get_db),
) -> VendorChangeRequestOut:
    req = compliance_service.verify_change_request(db, current_user, request_id, payload)
    return VendorChangeRequestOut.model_validate(req)


# ------------------------ [ACTION] Route: POST /api/v1/vendors/change-requests/{request_id}/decide | Service: compliance_service.decide_change_request | Schemas: VendorChangeDecisionRequest, VendorChangeRequestOut
@router.post(
    "/vendors/change-requests/{request_id}/decide",
    response_model=VendorChangeRequestOut,
)
def decide_change_request(
    request_id: int,
    payload: VendorChangeDecisionRequest,
    current_user: User = Depends(require_roles(UserRole.COMPLIANCE_MANAGER)),
    db: Session = Depends(get_db),
) -> VendorChangeRequestOut:
    req = compliance_service.decide_change_request(db, current_user, request_id, payload)
    return VendorChangeRequestOut.model_validate(req)


# ------------------------ [READ] Route: GET /api/v1/vendors | Service: vendor_service.list_vendors | Schemas: PaginatedVendorsOut
@router.get("/vendors", response_model=PaginatedVendorsOut)
def list_vendors(
    status_filter: VendorStatus | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(
        require_roles(
            UserRole.VERIFICATION_OFFICER,
            UserRole.COMPLIANCE_MANAGER,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.AUDITOR,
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


# ------------------------ [READ] Route: GET /api/v1/vendors/{vendor_id} | Service: vendor_service.get_vendor_detail | Schemas: VendorOut
@router.get("/vendors/{vendor_id}", response_model=VendorOut)
def get_vendor_detail(
    vendor_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.VERIFICATION_OFFICER,
            UserRole.COMPLIANCE_MANAGER,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.get_vendor_detail(db, current_user, vendor_id)


# ------------------------ [READ] Route: GET /api/v1/vendors/{vendor_id}/bank-details | Service: compliance_service.get_unmasked_bank_details | Schemas: UnmaskedBankDetailsOut
@router.get("/vendors/{vendor_id}/bank-details", response_model=UnmaskedBankDetailsOut)
def get_vendor_bank_details(
    vendor_id: int,
    reason: str = Query(..., min_length=10, max_length=500),
    current_user: User = Depends(require_permissions("vendor.bank.view")),
    db: Session = Depends(get_db),
) -> UnmaskedBankDetailsOut:
    return compliance_service.get_unmasked_bank_details(db, current_user, vendor_id, reason)


# ------------------------ [READ] Route: GET /api/v1/vendors/{vendor_id}/versions | Service: vendor_service.list_vendor_versions | Schemas: VendorVersionOut
@router.get("/vendors/{vendor_id}/versions", response_model=list[VendorVersionOut])
def get_vendor_versions(
    vendor_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.VERIFICATION_OFFICER,
            UserRole.COMPLIANCE_MANAGER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> list[VendorVersionOut]:
    versions = vendor_service.list_vendor_versions(db, current_user, vendor_id)
    return [VendorVersionOut.model_validate(v) for v in versions]


# ------------------------ [READ] Route: GET /api/v1/vendors/{vendor_id}/versions/compare | Service: compliance_service.compare_vendor_versions | Schemas: VersionCompareOut
@router.get("/vendors/{vendor_id}/versions/compare", response_model=VersionCompareOut)
def compare_vendor_versions(
    vendor_id: int,
    from_version: int = Query(..., alias="from", ge=1),
    to_version: int = Query(..., alias="to", ge=1),
    _: User = Depends(
        require_roles(
            UserRole.VERIFICATION_OFFICER,
            UserRole.COMPLIANCE_MANAGER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> VersionCompareOut:
    return compliance_service.compare_vendor_versions(db, vendor_id, from_version, to_version)


# ------------------------ [READ] Route: GET /api/v1/documents/{doc_id}/download | Service: vendor_service.get_document_for_download
@router.get("/documents/{doc_id}/download")
@limiter.limit("50/hour")
def download_document(
    request: Request,
    doc_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.VERIFICATION_OFFICER,
            UserRole.COMPLIANCE_MANAGER,
            UserRole.AUDITOR,
        )
    ),
    db: Session = Depends(get_db),
) -> Response:
    doc, content = vendor_service.get_document_for_download(db, current_user, doc_id)
    return Response(
        content=content,
        media_type=doc.content_type,
        headers={"Content-Disposition": f'attachment; filename="{doc.original_filename}"'},
    )


# ------------------------ [ACTION] Route: POST /api/v1/vendors/{vendor_id}/start-verification | Service: vendor_service.start_verification | Schemas: VendorOut
@router.post("/vendors/{vendor_id}/start-verification", response_model=VendorOut)
def start_verification(
    vendor_id: int,
    current_user: User = Depends(require_roles(UserRole.VERIFICATION_OFFICER)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.start_verification(db, current_user, vendor_id)


# ------------------------ [ACTION] Route: POST /api/v1/vendors/{vendor_id}/documents/{doc_id}/decision | Service: vendor_service.decide_document | Schemas: DocumentDecisionRequest, VendorDocumentOut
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


# ------------------------ [ACTION] Route: POST /api/v1/vendors/{vendor_id}/return | Service: vendor_service.return_vendor | Schemas: VendorOut, VerificationCommentRequest
@router.post("/vendors/{vendor_id}/return", response_model=VendorOut)
def return_vendor(
    vendor_id: int,
    payload: VerificationCommentRequest,
    current_user: User = Depends(require_roles(UserRole.VERIFICATION_OFFICER)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.return_vendor(db, current_user, vendor_id, payload)


# ------------------------ [ACTION] Route: POST /api/v1/vendors/{vendor_id}/approve | Service: vendor_service.approve_vendor | Schemas: VendorOut, VerificationApproveRequest
@router.post("/vendors/{vendor_id}/approve", response_model=VendorOut)
def approve_vendor(
    vendor_id: int,
    payload: VerificationApproveRequest | None = None,
    current_user: User = Depends(require_roles(UserRole.VERIFICATION_OFFICER)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.approve_vendor(db, current_user, vendor_id, payload)


# ------------------------ [ACTION] Route: POST /api/v1/vendors/{vendor_id}/recommend | Service: compliance_service.recommend_vendor_decision | Schemas: ComplianceRecommendRequest, VendorOut
@router.post("/vendors/{vendor_id}/recommend", response_model=VendorOut)
def recommend_vendor(
    vendor_id: int,
    payload: ComplianceRecommendRequest,
    current_user: User = Depends(require_roles(UserRole.VERIFICATION_OFFICER)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return compliance_service.recommend_vendor_decision(db, current_user, vendor_id, payload)


# ------------------------ [ACTION] Route: POST /api/v1/vendors/{vendor_id}/final-decision | Service: compliance_service.final_decide_vendor | Schemas: ComplianceFinalDecisionRequest, VendorOut
@router.post("/vendors/{vendor_id}/final-decision", response_model=VendorOut)
def final_decision_vendor(
    vendor_id: int,
    payload: ComplianceFinalDecisionRequest,
    current_user: User = Depends(require_roles(UserRole.COMPLIANCE_MANAGER)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return compliance_service.final_decide_vendor(db, current_user, vendor_id, payload)


# ------------------------ [ACTION] Route: POST /api/v1/vendors/{vendor_id}/reject | Service: vendor_service.reject_vendor | Schemas: VendorOut, VerificationCommentRequest
@router.post("/vendors/{vendor_id}/reject", response_model=VendorOut)
def reject_vendor(
    vendor_id: int,
    payload: VerificationCommentRequest,
    current_user: User = Depends(require_roles(UserRole.VERIFICATION_OFFICER)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return vendor_service.reject_vendor(db, current_user, vendor_id, payload)


# ------------------------ [ACTION] Route: POST /api/v1/vendors/{vendor_id}/suspend | Service: compliance_service.suspend_vendor | Schemas: VendorOut, VendorStatusReasonRequest
@router.post("/vendors/{vendor_id}/suspend", response_model=VendorOut)
def suspend_vendor(
    vendor_id: int,
    payload: VendorStatusReasonRequest,
    current_user: User = Depends(require_roles(UserRole.COMPLIANCE_MANAGER)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return compliance_service.suspend_vendor(db, current_user, vendor_id, payload)


# ------------------------ [ACTION] Route: POST /api/v1/vendors/{vendor_id}/reinstate | Service: compliance_service.reinstate_vendor | Schemas: VendorOut, VendorStatusReasonRequest
@router.post("/vendors/{vendor_id}/reinstate", response_model=VendorOut)
def reinstate_vendor(
    vendor_id: int,
    payload: VendorStatusReasonRequest,
    current_user: User = Depends(require_roles(UserRole.COMPLIANCE_MANAGER)),
    db: Session = Depends(get_db),
) -> VendorOut:
    return compliance_service.reinstate_vendor(db, current_user, vendor_id, payload)


# ------------------------ [READ] Route: GET /api/v1/vendors/{vendor_id}/scorecard | Service: receiving_service.get_vendor_scorecard | Schemas: VendorScorecardOut
@router.get("/vendors/{vendor_id}/scorecard", response_model=VendorScorecardOut)
def get_vendor_scorecard(
    vendor_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.VERIFICATION_OFFICER,
            UserRole.COMPLIANCE_MANAGER,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.APPROVER,
            UserRole.SENIOR_FINANCE_APPROVER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> VendorScorecardOut:
    return receiving_service.get_vendor_scorecard(db, current_user, vendor_id)
