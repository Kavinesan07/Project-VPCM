from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.security import create_access_token, hash_password, verify_password
from app.dbmodel.models import AuditLog, User, Vendor, VendorVersion
from app.schemas.auth import LoginRequest, VendorRegisterRequest

#--------------------------------------------------------------------------------------------- register_class
def register_vendor(db: Session, payload: VendorRegisterRequest) -> tuple[User, Vendor]:
    existing = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    if existing is not None:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Registration failed.",
            details=[{"field": "email", "message": "Email is already registered."}],
        )

    vendor = Vendor(legal_name=payload.legal_name, status="DRAFT", version=1)
    db.add(vendor)
    db.flush()

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        full_name=payload.legal_name[:150],
        role="VENDOR",
        vendor_id=vendor.id,
        is_active=True,
    )
    db.add(user)
    db.flush()

    db.add(
        VendorVersion(
            vendor_id=vendor.id,
            version_number=1,
            snapshot={"legal_name": vendor.legal_name, "status": vendor.status, "bank_account_number": None},
            changed_by=user.id,
        )
    )
    db.add(
        AuditLog(
            actor_id=user.id,
            action="VENDOR_REGISTERED",
            entity_type="VENDOR",
            entity_id=str(vendor.id),
            details={"to_status": "DRAFT", "email": user.email},
        )
    )
    db.commit()
    db.refresh(user)
    db.refresh(vendor)
    return user, vendor
#----------------------------------------------------------------------------------------- login_class

def login_user(db: Session, payload: LoginRequest) -> tuple[str, User]:
    user = db.scalar(select(User).where(func.lower(User.email) == payload.email))

    # Same error for wrong email, wrong password, or inactive user (§8)
    if user is None or not verify_password(payload.password, user.password_hash) or not user.is_active:
        db.add(
            AuditLog(
                actor_id=user.id if user else None,
                action="LOGIN_FAILED",
                entity_type="USER",
                entity_id=str(user.id) if user else None,
                details={"email": payload.email},
            )
        )
        db.commit()
        raise AppError(
            status_code=401,
            code="UNAUTHORIZED",
            message="Invalid email or password.",
        )

    token = create_access_token(user.id)
    db.add(
        AuditLog(
            actor_id=user.id,
            action="LOGIN_SUCCESS",
            entity_type="USER",
            entity_id=str(user.id),
            details={"role": user.role},
        )
    )
    db.commit()
    return token, user