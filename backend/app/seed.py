import argparse
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.encryption import encrypt_bank_account
from app.core.jurisdiction import mask_bank_account
from app.core.rbac import ensure_rbac_seeded, sync_user_roles
from app.core.security import hash_password
from app.dbmodel.base import Base
from app.dbmodel.enums import (
    DocumentDecision,
    DocumentType,
    OrganizationType,
    UserRole,
    VendorMemberRole,
    VendorStatus,
)
from app.dbmodel.models import (
    Category,
    User,
    Vendor,
    VendorDocument,
    VendorMember,
    VendorVersion,
)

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
            email_verified=True,
            approval_limit=approval_limit,
            vendor_id=vendor_id,
        )
        db.add(user)
        db.flush()
    sync_user_roles(db, user, [role.value])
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

    now = datetime.now(UTC)
    is_approved = status in (VendorStatus.APPROVED, VendorStatus.ACTIVE)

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
        bank_account_number=encrypt_bank_account(bank_account) if bank_account else None,
        bank_account_last4=bank_account[-4:] if bank_account else None,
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
    if (
        db.scalar(select(VendorMember).where(VendorMember.user_id == vendor_user.id))
        is None
    ):
        db.add(
            VendorMember(
                vendor_id=vendor.id,
                user_id=vendor_user.id,
                member_role=VendorMemberRole.OWNER.value,
                is_active=True,
            )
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
                "bank_account_number": mask_bank_account(bank_account),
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


def _migrate_old_demo_emails(db: Session) -> None:
    for suffix in ("@vpcm.local", "@vpcm.com"):
        for user in db.scalars(select(User).where(User.email.like(f"%{suffix}"))).all():
            new_email = user.email.replace(suffix, "@gmail.com")
            if db.scalar(select(User.id).where(func.lower(User.email) == new_email)) is None:
                user.email = new_email
        for vendor in db.scalars(
            select(Vendor).where(Vendor.business_email.like(f"%{suffix}"))
        ).all():
            vendor.business_email = vendor.business_email.replace(suffix, "@gmail.com")
    db.flush()


def seed_database(db: Session) -> None:
    ensure_rbac_seeded(db)
    _migrate_old_demo_emails(db)

    # 3 categories (1 inactive)
    _get_or_create_category(db, "IT Equipment", is_active=True)
    _get_or_create_category(db, "Office Furniture", is_active=True)
    _get_or_create_category(db, "Legacy Stationery", is_active=False)

    # 2 Verification Officers
    v1 = _get_or_create_user(
        db, "verifier1@gmail.com", "Verification Officer 1", UserRole.VERIFICATION_OFFICER
    )
    _get_or_create_user(
        db, "verifier2@gmail.com", "Verification Officer 2", UserRole.VERIFICATION_OFFICER
    )

    # 2 Procurement Officers
    _get_or_create_user(
        db, "procurement1@gmail.com", "Procurement Officer 1", UserRole.PROCUREMENT_OFFICER
    )
    _get_or_create_user(
        db, "procurement2@gmail.com", "Procurement Officer 2", UserRole.PROCUREMENT_OFFICER
    )

    # 3 Approvers (50k, 250k, 1M)
    _get_or_create_user(
        db,
        "approver50k@gmail.com",
        "Approver 50k",
        UserRole.APPROVER,
        approval_limit=Decimal("50000.00"),
    )
    _get_or_create_user(
        db,
        "approver250k@gmail.com",
        "Approver 250k",
        UserRole.APPROVER,
        approval_limit=Decimal("250000.00"),
    )
    _get_or_create_user(
        db,
        "approver1m@gmail.com",
        "Approver 1M",
        UserRole.APPROVER,
        approval_limit=Decimal("1000000.00"),
    )

    # 1 Admin, 1 inactive user & Phase 2 compliance/eval/finance/receiving/auditor accounts
    _get_or_create_user(db, "admin@gmail.com", "System Admin", UserRole.ADMIN)
    _get_or_create_user(
        db, "compliance1@gmail.com", "Compliance Manager 1", UserRole.COMPLIANCE_MANAGER
    )
    _get_or_create_user(db, "evaluator1@gmail.com", "Evaluator 1", UserRole.EVALUATOR)
    _get_or_create_user(db, "evaluator2@gmail.com", "Evaluator 2", UserRole.EVALUATOR)
    _get_or_create_user(
        db,
        "seniorfinance@gmail.com",
        "Senior Finance Approver",
        UserRole.SENIOR_FINANCE_APPROVER,
        approval_limit=Decimal("2000000.00"),
    )
    _get_or_create_user(
        db, "receiving1@gmail.com", "Receiving Officer 1", UserRole.RECEIVING_OFFICER
    )
    _get_or_create_user(db, "auditor1@gmail.com", "Auditor 1", UserRole.AUDITOR)
    _get_or_create_user(
        db,
        "inactive@gmail.com",
        "Inactive Staff",
        UserRole.PROCUREMENT_OFFICER,
        is_active=False,
    )

    # 3 approved vendors + 1 vendor in DRAFT
    _seed_vendor(
        db,
        email="vendor1@gmail.com",
        legal_name="Alpha Tech Supplies Ltd",
        status=VendorStatus.ACTIVE,
        verifier=v1,
        reg_no="RC-100001",
        tax_id="TX100000001",
        phone="+15551000001",
        bank_account="123456789001",
    )
    _seed_vendor(
        db,
        email="vendor2@gmail.com",
        legal_name="Beta Office Solutions Ltd",
        status=VendorStatus.ACTIVE,
        verifier=v1,
        reg_no="RC-100002",
        tax_id="TX100000002",
        phone="+15551000002",
        bank_account="123456789002",
    )
    _seed_vendor(
        db,
        email="vendor3@gmail.com",
        legal_name="Gamma Industrial Corp",
        status=VendorStatus.ACTIVE,
        verifier=v1,
        reg_no="RC-100003",
        tax_id="TX100000003",
        phone="+15551000003",
        bank_account="123456789003",
    )
    _seed_vendor(
        db,
        email="vendor.draft@gmail.com",
        legal_name="Delta Draft Trading Co",
        status=VendorStatus.DRAFT,
    )

    db.commit()


def _ensure_db_and_tables(db_url: str) -> None:
    parsed = make_url(db_url)
    db_name = parsed.database
    master_engine = create_engine(parsed.set(database="master"), isolation_level="AUTOCOMMIT")
    try:
        with master_engine.connect() as conn:
            conn.execute(text(f"IF DB_ID('{db_name}') IS NULL CREATE DATABASE [{db_name}];"))
            conn.execute(text(f"ALTER DATABASE [{db_name}] SET READ_COMMITTED_SNAPSHOT ON;"))
    finally:
        master_engine.dispose()

    target_engine = create_engine(db_url, pool_pre_ping=True)
    Base.metadata.create_all(bind=target_engine)
    target_engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed VPCM sample data.")
    parser.add_argument(
        "--target",
        choices=["test", "main"],
        default="test",
        help="Target database: 'test' (VPCM_TEST, default) or 'main' (VPCM).",
    )
    args = parser.parse_args()

    target_url = settings.TEST_DATABASE_URL if args.target == "test" else settings.DATABASE_URL
    db_label = make_url(target_url).database
    _ensure_db_and_tables(target_url)

    engine = create_engine(target_url, pool_pre_ping=True)
    SessionTarget = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with SessionTarget() as session:
        seed_database(session)
    engine.dispose()

    print(f"Seed complete on [{db_label}]. Demo password for all accounts: {DEMO_PASSWORD}")
