import hashlib
import logging
import secrets
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.passwords import validate_strong_password
from app.core.rbac import get_user_role_names, resolve_vendor_context, sync_user_roles
from app.core.security import create_access_token, hash_password, verify_password
from app.dbmodel.base import utc_now
from app.dbmodel.enums import UserRole, VendorMemberRole
from app.dbmodel.models import (
    EmailVerificationToken,
    RefreshToken,
    User,
    Vendor,
    VendorMember,
    VendorMemberInvite,
    VendorVersion,
)
from app.schemas.auth import (
    AcceptInviteRequest,
    ChangePasswordRequest,
    LoginRequest,
    UserOut,
    VendorRegisterRequest,
)
from app.services.audit_helper import write_audit

logger = logging.getLogger("vpcm.auth")


# ------------------------ Internal helper | Used by: _issue_refresh_token, accept_vendor_invite, logout_refresh_token
def _hash_opaque_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


# ------------------------ Used by routes: POST /api/v1/auth/verify-email (auth.py) [ACTION]; POST /api/v1/auth/accept-invite (auth.py) [CREATE] 
def build_user_out(db: Session, user: User) -> UserOut:
    role_names = sorted(get_user_role_names(db, user))
    vendor_id, member_role = resolve_vendor_context(db, user)
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        roles=role_names,
        vendor_id=vendor_id,
        member_role=member_role,
        is_active=user.is_active,
        email_verified=user.email_verified,
        must_change_password=user.must_change_password,
        approval_limit=user.approval_limit,
    )

# ----------------------------------------------------------------------------------------------------- for new register
def register_vendor(
    db: Session,
    payload: VendorRegisterRequest,
    *,
    require_email_verification: bool = False,
) -> tuple[User, Vendor, str | None]:
    existing = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    if existing is not None:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Registration failed.",
            details=[{"field": "email", "message": "Email is already registered."}],
        )

    if require_email_verification:
        validate_strong_password(payload.password, email=payload.email)

    vendor = Vendor(legal_name=payload.legal_name, status="DRAFT", version=1)
    db.add(vendor)
    db.flush()

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        full_name=payload.legal_name[:150],
        role=UserRole.VENDOR.value,
        vendor_id=vendor.id,
        is_active=True,
        email_verified=not require_email_verification,
    )
    db.add(user)
    db.flush()
    sync_user_roles(db, user, [UserRole.VENDOR.value])
    db.add(
        VendorMember(
            vendor_id=vendor.id,
            user_id=user.id,
            member_role=VendorMemberRole.OWNER.value,
            is_active=True,
        )
    )

    verification_token: str | None = None
    if require_email_verification:
        verification_token = secrets.token_urlsafe(32)
        db.add(
            EmailVerificationToken(
                user_id=user.id,
                token_hash=_hash_opaque_token(verification_token),
                expires_at=utc_now() + timedelta(hours=24),
            )
        )
        logger.info("Email verification link for %s: /verify-email?token=%s", user.email, verification_token)

    db.add(
        VendorVersion(
            vendor_id=vendor.id,
            version_number=1,
            snapshot={
                "legal_name": vendor.legal_name,
                "status": vendor.status,
                "bank_account_number": None,
            },
            changed_by=user.id,
        )
    )
    write_audit(
        db,
        actor_id=user.id,
        action="VENDOR_REGISTERED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={"to_status": "DRAFT", "email": user.email},
    )
    db.commit()
    db.refresh(user)
    db.refresh(vendor)
    return user, vendor, verification_token

# -------------------------------------------------------------------------------------------------- for login 
def verify_email_token(db: Session, token: str) -> User:
    token_hash = _hash_opaque_token(token)
    row = db.scalar(
        select(EmailVerificationToken).where(EmailVerificationToken.token_hash == token_hash)
    )
    now = utc_now()
    if row is None or row.used_at is not None or row.expires_at <= now:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Invalid or expired verification token.",
        )

    user = db.get(User, row.user_id)
    if user is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="User not found.")

    row.used_at = now
    user.email_verified = True
    write_audit(
        db,
        actor_id=user.id,
        action="EMAIL_VERIFIED",
        entity_type="USER",
        entity_id=user.id,
        details={"email": user.email},
    )
    db.commit()
    db.refresh(user)
    return user


# ----------------------------------------------------------- Used by routes: POST /api/v1/auth/accept-invite (auth.py) [CREATE]
def accept_vendor_invite(db: Session, payload: AcceptInviteRequest) -> tuple[str, str, User]:
    token_hash = _hash_opaque_token(payload.token)
    invite = db.scalar(
        select(VendorMemberInvite).where(VendorMemberInvite.token_hash == token_hash)
    )
    now = utc_now()
    if invite is None or invite.accepted_at is not None or invite.expires_at <= now:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Invalid or expired member invitation token.",
        )

    validate_strong_password(payload.password, email=invite.email)

    existing = db.scalar(select(User).where(func.lower(User.email) == invite.email.lower()))
    if existing is not None:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Email is already registered.",
        )

    user = User(
        email=invite.email.lower(),
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        role=UserRole.VENDOR.value,
        vendor_id=invite.vendor_id,
        is_active=True,
        email_verified=True,
    )
    db.add(user)
    db.flush()
    sync_user_roles(db, user, [UserRole.VENDOR.value])
    db.add(
        VendorMember(
            vendor_id=invite.vendor_id,
            user_id=user.id,
            member_role=invite.member_role,
            is_active=True,
        )
    )
    invite.accepted_at = now

    write_audit(
        db,
        actor_id=user.id,
        action="VENDOR_MEMBER_ACCEPTED",
        entity_type="VENDOR",
        entity_id=invite.vendor_id,
        details={"email": user.email, "member_role": invite.member_role},
    )
    access_token = create_access_token(user.id)
    raw_refresh = _issue_refresh_token(db, user.id, family_id=uuid4().hex)
    db.commit()
    db.refresh(user)
    return access_token, raw_refresh, user


# ------------------------------------------- Internal helper (_issue_refresh_token) | Used by: accept_vendor_invite, login_user
def _issue_refresh_token(db: Session, user_id: int, *, family_id: str) -> str:
    raw_refresh = secrets.token_urlsafe(48)
    row = RefreshToken(
        user_id=user_id,
        token_hash=_hash_opaque_token(raw_refresh),
        family_id=family_id,
        expires_at=utc_now() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(row)
    db.flush()
    return raw_refresh


# ------------------------------------------------------------------- Used by routes: POST /api/v1/auth/login (auth.py) [ACTION]
def login_user(db: Session, payload: LoginRequest) -> tuple[str, str, User]:
    user = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    now = utc_now()

    if user is not None and user.locked_until is not None and user.locked_until > now:
        write_audit(
            db,
            actor_id=user.id,
            action="LOGIN_FAILED",
            entity_type="USER",
            entity_id=user.id,
            details={"email": payload.email, "reason": "ACCOUNT_LOCKED"},
        )
        db.commit()
        raise AppError(
            status_code=401,
            code="ACCOUNT_LOCKED",
            message="Account temporarily locked due to failed login attempts. Try again later.",
        )

    # Check active vendor membership if user is a vendor
    if user is not None and user.role == UserRole.VENDOR.value:
        member = db.scalar(select(VendorMember).where(VendorMember.user_id == user.id))
        if member is not None and not member.is_active:
            user = None

    if user is None or not verify_password(payload.password, user.password_hash) or not user.is_active:
        if user is not None:
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= 10:
                user.locked_until = now + timedelta(minutes=15)
                user.failed_login_attempts = 0
        write_audit(
            db,
            actor_id=user.id if user else None,
            action="LOGIN_FAILED",
            entity_type="USER",
            entity_id=user.id if user else None,
            details={"email": payload.email},
        )
        db.commit()
        raise AppError(
            status_code=401,
            code="UNAUTHORIZED",
            message="Invalid email or password.",
        )

    user.failed_login_attempts = 0
    user.locked_until = None
    access_token = create_access_token(user.id)
    raw_refresh = _issue_refresh_token(db, user.id, family_id=uuid4().hex)

    write_audit(
        db,
        actor_id=user.id,
        action="LOGIN_SUCCESS",
        entity_type="USER",
        entity_id=user.id,
        details={"role": user.role},
    )
    db.commit()
    return access_token, raw_refresh, user


# ----------------------------------------------------------------- Used by routes: POST /api/v1/auth/refresh (auth.py) [ACTION]
def rotate_refresh_token(db: Session, raw_refresh: str | None) -> tuple[str, str, User]:
    if not raw_refresh:
        raise AppError(status_code=401, code="UNAUTHORIZED", message="Refresh token missing.")

    token_hash = _hash_opaque_token(raw_refresh)
    token_row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    now = utc_now()

    if token_row is None:
        raise AppError(status_code=401, code="UNAUTHORIZED", message="Invalid refresh token.")

    if token_row.revoked_at is not None:
        # Reuse detected -> revoke entire token family (P2-14)
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == token_row.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        write_audit(
            db,
            actor_id=token_row.user_id,
            action="TOKEN_REUSE_DETECTED",
            entity_type="REFRESH_TOKEN",
            entity_id=token_row.id,
            details={"family_id": token_row.family_id},
        )
        db.commit()
        raise AppError(
            status_code=401,
            code="UNAUTHORIZED",
            message="Refresh token reuse detected. Session revoked.",
        )

    if token_row.expires_at <= now:
        token_row.revoked_at = now
        db.commit()
        raise AppError(status_code=401, code="UNAUTHORIZED", message="Refresh token expired.")

    user = db.get(User, token_row.user_id)
    if user is None or not user.is_active:
        token_row.revoked_at = now
        db.commit()
        raise AppError(status_code=401, code="UNAUTHORIZED", message="Invalid or inactive user.")

    token_row.revoked_at = now
    new_raw = secrets.token_urlsafe(48)
    new_row = RefreshToken(
        user_id=user.id,
        token_hash=_hash_opaque_token(new_raw),
        family_id=token_row.family_id,
        expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(new_row)
    db.flush()
    token_row.replaced_by_id = new_row.id

    access_token = create_access_token(user.id)
    db.commit()
    return access_token, new_raw, user


# ------------------------------------------------------------------ Used by routes: POST /api/v1/auth/logout (auth.py) [ACTION]
def logout_refresh_token(db: Session, raw_refresh: str | None) -> None:
    if not raw_refresh:
        return
    token_hash = _hash_opaque_token(raw_refresh)
    token_row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    if token_row is None:
        return
    now = utc_now()
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == token_row.family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.commit()


# --------------------------------------------------------- Used by routes: POST /api/v1/auth/change-password (auth.py) [ACTION]
def change_user_password(
    db: Session, user: User, payload: ChangePasswordRequest
) -> None:
    if not verify_password(payload.current_password, user.password_hash):
        raise AppError(
            status_code=401,
            code="UNAUTHORIZED",
            message="Current password is incorrect.",
        )

    validate_strong_password(payload.new_password, email=user.email)
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False

    # Revoke active refresh tokens after password change
    now = utc_now()
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    write_audit(
        db,
        actor_id=user.id,
        action="PASSWORD_CHANGED",
        entity_type="USER",
        entity_id=user.id,
        details={"email": user.email},
    )
    db.commit()
