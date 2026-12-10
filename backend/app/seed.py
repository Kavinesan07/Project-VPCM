from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.jurisdiction import mask_bank_account
from app.core.security import hash_password
from app.database import SessionLocal
from app.dbmodel.enums import (
    DocumentDecision,
    DocumentType,
    OrganizationType,
    UserRole,
    VendorStatus,
)
from app.dbmodel.models import Category, User, Vendor, VendorDocument, VendorVersion

DEMO_PASSWORD = "Password123!"


def _get_or_create_category(db: Session, name: str, is_active: bool) -> Category:
    cat = db.scalar(select(Category).where(Category.name == name))
    if cat is None:
        cat = Category(name=name, is_active=is_active)
        db.add(cat)
        db.flush()
    return cat


def _get_or_create_user(
    db: Session,
    email: str,
    full_name: str,
    role: UserRole,
    is_active: bool = True,
    approval_limit: Decimal | None = None,
    vendor_id: int | None = None,
) -> User:
    user = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
    if user is None:
        user = User(
            email=email.lower(),
            password_hash=hash_password(DEMO_PASSWORD),
            full_name=full_name,
            role=role.value,
            is_active=is_active,
            approval_limit=approval_limit,
            vendor_id=vendor_id,
        )
        db.add(user)
        db.flush()
    return user


def _seed_vendor(
    db: Session,
    *,
    email: str,
    legal_name: str,
    status: VendorStatus,
    verifier: User | None = None,
    reg_no: str | None = None,
    tax_id: str | None = None,
    phone: str | None = None,
    bank_account: str | None = None,
) -> Vendor:
    existing_user = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
    if existing_user and existing_user.vendor_id:
        return db.get(Vendor, existing_user.vendor_id)

    now = datetime.now(timezone.utc)
    is_approved = status == VendorStatus.APPROVED

    vendor = Vendor(
        legal_name=legal_name,
        registration_number=reg_no,
        tax_id=tax_id,
        organization_type=OrganizationType.PRIVATE_LIMITED.value if is_approved else None,
        address_line="100 Commerce Way" if is_approved else None,
        city="Demoville" if is_approved else None,
        contact_name=f"{legal_name} Contact" if is_approved else None,
        business_email=email.lower() if is_approved else None,
        phone=phone,
        bank_name="Demo National Bank" if is_approved else None,
        bank_account_number=bank_account,
        declaration_accepted=is_approved,
        declaration_version="v1" if is_approved else None,
        declaration_accepted_at=now if is_approved else None,
        status=status.value,
        verifier_id=verifier.id if (is_approved and verifier) else None,
        version=1,
        submitted_at=now if is_approved else None,
        verified_at=now if is_approved else None,
    )
    db.add(vendor)
    db.flush()

    vendor_user = _get_or_create_user(
        db,
        email=email,
        full_name=legal_name,
        role=UserRole.VENDOR,
        vendor_id=vendor.id,
    )

    db.add(
        VendorVersion(
            vendor_id=vendor.id,
            version_number=1,
            snapshot={
                "legal_name": vendor.legal_name,
                "registration_number": vendor.registration_number,
                "tax_id": vendor.tax_id,
                "status": vendor.status,
                "bank_account_number": mask_bank_account(vendor.bank_account_number),
            },
            changed_by=vendor_user.id,
        )
    )

    if is_approved and verifier is not None:
        for doc_type in DocumentType:
            db.add(
                VendorDocument(
                    vendor_id=vendor.id,
                    document_type=doc_type.value,
                    original_filename=f"{doc_type.value.lower()}.pdf",
                    stored_filename=f"seed-{vendor.id}-{doc_type.value.lower()}.pdf",
                    content_type="application/pdf",
                    file_size=1024,
                    is_current=True,
                    decision=DocumentDecision.VERIFIED.value,
                    decided_by=verifier.id,
                    decided_at=now,
                    uploaded_by=vendor_user.id,
                )
            )

    return vendor


def _migrate_local_demo_emails(db: Session) -> None:
    for user in db.scalars(select(User).where(User.email.like("%@vpcm.local"))).all():
        new_email = user.email.replace("@vpcm.local", "@vpcm.com")
        if db.scalar(select(User.id).where(func.lower(User.email) == new_email)) is None:
            user.email = new_email
    for vendor in db.scalars(select(Vendor).where(Vendor.business_email.like("%@vpcm.local"))).all():
        vendor.business_email = vendor.business_email.replace("@vpcm.local", "@vpcm.com")
    db.flush()


def seed_database(db: Session) -> None:
    _migrate_local_demo_emails(db)

    # 3 categories (1 inactive)
    _get_or_create_category(db, "IT Equipment", is_active=True)
    _get_or_create_category(db, "Office Furniture", is_active=True)
    _get_or_create_category(db, "Legacy Stationery", is_active=False)

    # 2 Verification Officers
    v1 = _get_or_create_user(db, "verifier1@vpcm.com", "Verification Officer 1", UserRole.VERIFICATION_OFFICER)
    _get_or_create_user(db, "verifier2@vpcm.com", "Verification Officer 2", UserRole.VERIFICATION_OFFICER)

    # 2 Procurement Officers
    _get_or_create_user(db, "" \
    "", "Procurement Officer 1", UserRole.PROCUREMENT_OFFICER)
    _get_or_create_user(db, "procurement2@vpcm.com", "Procurement Officer 2", UserRole.PROCUREMENT_OFFICER)

    # 3 Approvers (50k, 250k, 1M)
    _get_or_create_user(
        db, "approver50k@vpcm.com", "Approver 50k", UserRole.APPROVER, approval_limit=Decimal("50000.00")
    )
    _get_or_create_user(
        db, "approver250k@vpcm.com", "Approver 250k", UserRole.APPROVER, approval_limit=Decimal("250000.00")
    )
    _get_or_create_user(
        db, "approver1m@vpcm.com", "Approver 1M", UserRole.APPROVER, approval_limit=Decimal("1000000.00")
    )

    # 1 Admin & 1 inactive user
    _get_or_create_user(db, "admin@vpcm.com", "System Admin", UserRole.ADMIN)
    _get_or_create_user(
        db, "inactive@vpcm.com", "Inactive Staff", UserRole.PROCUREMENT_OFFICER, is_active=False
    )

    # 3 approved vendors + 1 vendor in DRAFT
    _seed_vendor(
        db,
        email="vendor1@vpcm.com",
        legal_name="Alpha Tech Supplies Ltd",
        status=VendorStatus.APPROVED,
        verifier=v1,
        reg_no="RC-100001",
        tax_id="TX100000001",
        phone="+15551000001",
        bank_account="123456789001",
    )
    _seed_vendor(
        db,
        email="vendor2@vpcm.com",
        legal_name="Beta Office Solutions Ltd",
        status=VendorStatus.APPROVED,
        verifier=v1,
        reg_no="RC-100002",
        tax_id="TX100000002",
        phone="+15551000002",
        bank_account="123456789002",
    )
    _seed_vendor(
        db,
        email="vendor3@vpcm.com",
        legal_name="Gamma Industrial Corp",
        status=VendorStatus.APPROVED,
        verifier=v1,
        reg_no="RC-100003",
        tax_id="TX100000003",
        phone="+15551000003",
        bank_account="123456789003",
    )
    _seed_vendor(
        db,
        email="vendor.draft@vpcm.com",
        legal_name="Delta Draft Trading Co",
        status=VendorStatus.DRAFT,
    )

    db.commit()


if __name__ == "__main__":
    with SessionLocal() as session:
        seed_database(session)
    print(f"Seed complete. Demo password for all accounts: {DEMO_PASSWORD}")
