from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import get_current_user
from app.database import get_db
from app.dbmodel.models import User
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    UserOut,
    VendorRegisterRequest,
    VendorRegisterResponse,
)
from app.services import auth_service

router = APIRouter(tags=["Auth"])


@router.post(
    "/auth/register-vendor",
    response_model=VendorRegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_vendor(
    payload: VendorRegisterRequest,
    db: Session = Depends(get_db),
) -> VendorRegisterResponse:
    user, vendor = auth_service.register_vendor(db, payload)
    return VendorRegisterResponse(
        user_id=user.id,
        vendor_id=vendor.id,
        email=user.email,
        role=user.role,
        legal_name=vendor.legal_name,
        vendor_status=vendor.status,
    )


@router.post("/auth/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    db: Session = Depends(get_db),
) -> LoginResponse:
    access_token, user = auth_service.login_user(db, payload)
    return LoginResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserOut.model_validate(user),
    )


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(current_user)