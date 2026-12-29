import secrets

from fastapi import APIRouter, Cookie, Depends, Header, Request, Response, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import get_current_user
from app.core.exceptions import AppError
from app.core.rate_limit import limiter
from app.database import get_db
from app.dbmodel.models import User
from app.schemas.auth import (
    AcceptInviteRequest,
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    UserOut,
    VendorRegisterRequest,
    VendorRegisterResponse,
    VerifyEmailRequest,
)
from app.services import auth_service

router = APIRouter(tags=["Auth"])


# -------------------------------------------- Route helper (_set_auth_cookies) | Used by: accept_invite, login, refresh_session
def _set_auth_cookies(response: Response, refresh_token: str) -> None:
    csrf_val = secrets.token_urlsafe(24)
    max_age = settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="strict",
        path="/api/v1/auth",
        max_age=max_age,
    )
    response.set_cookie(
        key="csrf_token",
        value=csrf_val,
        httponly=False,
        secure=settings.COOKIE_SECURE,
        samesite="strict",
        path="/",
        max_age=max_age,
    )


# ----------------------------------------------------------------- Route helper (_clear_auth_cookies) | Used by: logout_session
def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie("refresh_token", path="/api/v1/auth")
    response.delete_cookie("csrf_token", path="/")


# ------------------------------------------------------ Route helper (_require_csrf) | Used by: logout_session, refresh_session
def _require_csrf(csrf_cookie: str | None, csrf_header: str | None) -> None:
    if not csrf_cookie or not csrf_header or not secrets.compare_digest(csrf_cookie, csrf_header):
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Invalid or missing CSRF token.",
        )


# ------------------------ [CREATE] Route: POST /api/v1/auth/register-vendor | Service: auth_service.register_vendor | Schemas: VendorRegisterRequest, VendorRegisterResponse
@router.post(
    "/auth/register-vendor",
    response_model=VendorRegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("3/hour")
def register_vendor(
    request: Request,
    payload: VendorRegisterRequest,
    db: Session = Depends(get_db),
) -> VendorRegisterResponse:
    user, vendor, _ = auth_service.register_vendor(db, payload, require_email_verification=False)
    return VendorRegisterResponse(
        user_id=user.id,
        vendor_id=vendor.id,
        email=user.email,
        role=user.role,
        legal_name=vendor.legal_name,
        vendor_status=vendor.status,
        email_verified=user.email_verified,
    )


# ------------------------ [ACTION] Route: POST /api/v1/auth/verify-email || Service: auth_service.verify_email_token, auth_service.build_user_out | Schemas: UserOut, VerifyEmailRequest
@router.post("/auth/verify-email", response_model=UserOut)
def verify_email(
    payload: VerifyEmailRequest,
    db: Session = Depends(get_db),
) -> UserOut:
    user = auth_service.verify_email_token(db, payload.token)
    return auth_service.build_user_out(db, user)


# ------------------------ [CREATE] Route: POST /api/v1/auth/accept-invite |||| Service: auth_service.accept_vendor_invite, auth_service.build_user_out | Schemas: AcceptInviteRequest, LoginResponse
@router.post(
    "/auth/accept-invite",
    response_model=LoginResponse,
    status_code=status.HTTP_201_CREATED,
)
def accept_invite(
    payload: AcceptInviteRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> LoginResponse:
    access_token, raw_refresh, user = auth_service.accept_vendor_invite(db, payload)
    _set_auth_cookies(response, raw_refresh)
    return LoginResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=auth_service.build_user_out(db, user),
    )


# ------------------------ [ACTION] Route: POST /api/v1/auth/login|| Service: auth_service.login_user, auth_service.build_user_out | Schemas: LoginRequest, LoginResponse
@router.post("/auth/login", response_model=LoginResponse)
@limiter.limit("5/minute")
def login(
    request: Request,
    payload: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> LoginResponse:
    access_token, raw_refresh, user = auth_service.login_user(db, payload)
    _set_auth_cookies(response, raw_refresh)
    return LoginResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=auth_service.build_user_out(db, user),
    )


# ------------------------ [ACTION] Route: POST /api/v1/auth/refresh || Service: auth_service.rotate_refresh_token, auth_service.build_user_out | Schemas: LoginResponse
@router.post("/auth/refresh", response_model=LoginResponse)
def refresh_session(
    response: Response,
    refresh_token: str | None = Cookie(default=None),
    csrf_cookie: str | None = Cookie(default=None, alias="csrf_token"),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    db: Session = Depends(get_db),
) -> LoginResponse:
    _require_csrf(csrf_cookie, x_csrf_token)
    access_token, new_refresh, user = auth_service.rotate_refresh_token(db, refresh_token)
    _set_auth_cookies(response, new_refresh)
    return LoginResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=auth_service.build_user_out(db, user),
    )


# ---------------------------------------- [ACTION] Route: POST /api/v1/auth/logout | Service: auth_service.logout_refresh_token
@router.post("/auth/logout")
def logout_session(
    response: Response,
    refresh_token: str | None = Cookie(default=None),
    csrf_cookie: str | None = Cookie(default=None, alias="csrf_token"),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    _require_csrf(csrf_cookie, x_csrf_token)
    auth_service.logout_refresh_token(db, refresh_token)
    _clear_auth_cookies(response)
    return {"status": "logged_out"}


# ------------------------ [ACTION] Route: POST /api/v1/auth/change-password | Service: auth_service.change_user_password || Schemas: ChangePasswordRequest
@router.post("/auth/change-password")
def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    auth_service.change_user_password(db, current_user, payload)
    return {"status": "password_updated"}


# --------------------------------------- [READ] Route: GET /api/v1/me | Service: auth_service.build_user_out || Schemas: UserOut
@router.get("/me", response_model=UserOut)
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    return auth_service.build_user_out(db, current_user)
