from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.core.rate_limit import limiter
from app.database import get_db
from app.schemas.auth import VendorRegisterRequest, VendorRegisterResponse
from app.services import auth_service

router = APIRouter(tags=["v2"])


# ------------------------ [CREATE] Route: POST /api/v2/auth/register-vendor | Service: auth_service.register_vendor | Schemas: VendorRegisterRequest, VendorRegisterResponse
@router.post(
    "/auth/register-vendor",
    response_model=VendorRegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("3/hour")
def register_vendor_v2(
    request: Request,
    payload: VendorRegisterRequest,
    db: Session = Depends(get_db),
) -> VendorRegisterResponse:
    user, vendor, verification_token = auth_service.register_vendor(
        db, payload, require_email_verification=True
    )
    return VendorRegisterResponse(
        user_id=user.id,
        vendor_id=vendor.id,
        email=user.email,
        role=user.role,
        legal_name=vendor.legal_name,
        vendor_status=vendor.status,
        email_verified=user.email_verified,
        verification_token=verification_token,
    )
