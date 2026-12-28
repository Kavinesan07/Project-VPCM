from collections.abc import Iterable
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dbmodel.enums import UserRole, VendorMemberRole
from app.dbmodel.models import (
    ApprovalPolicy,
    Permission,
    Role,
    RolePermission,
    User,
    UserRoleLink,
    VendorMember,
)

ROLE_DESCRIPTIONS: dict[str, str] = {
    UserRole.VENDOR.value: "External supplier company user",
    UserRole.VERIFICATION_OFFICER.value: "Verifies vendor KYC documents and recommends compliance decision",
    UserRole.COMPLIANCE_MANAGER.value: "Makes final vendor compliance approval, suspension, and bank-change decisions",
    UserRole.PROCUREMENT_OFFICER.value: "Manages requirements, invitations, evaluations, recommendations, and PO lifecycle",
    UserRole.EVALUATOR.value: "Evaluation panel member scoring bids after conflict declaration",
    UserRole.APPROVER.value: "Approves or rejects purchase recommendations within limit",
    UserRole.SENIOR_FINANCE_APPROVER.value: "Senior finance approver for high-value bands and unmasked bank view",
    UserRole.RECEIVING_OFFICER.value: "Records physical PO receipts and raises delivery discrepancies",
    UserRole.AUDITOR.value: "Read-only compliance auditor with full history and CSV audit export",
    UserRole.ADMIN.value: "System administrator for users, categories, approval policy, and compliance jobs",
}

ROLE_PERMISSIONS: dict[str, tuple[str, ...]] = {
    UserRole.VENDOR.value: (
        "vendor.profile.read",
        "vendor.profile.write",
        "vendor.document.write",
        "vendor.document.read",
        "vendor.members.manage",
        "quotation.read",
        "quotation.write",
        "po.read",
        "po.acknowledge",
        "requirement.read",
        "category.read",
        "notification.read",
    ),
    UserRole.VERIFICATION_OFFICER.value: (
        "vendor.read",
        "vendor.document.read",
        "vendor.verify",
        "vendor.recommend",
        "vendor.versions.read",
        "change_request.verify",
        "category.read",
        "notification.read",
    ),
    UserRole.COMPLIANCE_MANAGER.value: (
        "vendor.read",
        "vendor.document.read",
        "vendor.final_decision",
        "vendor.suspend",
        "vendor.reinstate",
        "vendor.versions.read",
        "change_request.decide",
        "compliance.dashboard",
        "category.read",
        "notification.read",
    ),
    UserRole.PROCUREMENT_OFFICER.value: (
        "vendor.read_approved",
        "category.read",
        "requirement.read",
        "requirement.write",
        "requirement.publish",
        "quotation.read_sealed",
        "evaluation.manage",
        "purchase.recommend",
        "purchase.read",
        "po.issue",
        "po.read",
        "po.cancel",
        "po.close",
        "discrepancy.resolve",
        "performance.rate",
        "notification.read",
    ),
    UserRole.EVALUATOR.value: (
        "requirement.read",
        "evaluation.declare",
        "evaluation.score",
        "evaluation.submit",
        "quotation.read_sealed",
        "notification.read",
    ),
    UserRole.APPROVER.value: (
        "requirement.read",
        "purchase.read",
        "purchase.approve",
        "purchase.reject",
        "po.read",
        "notification.read",
    ),
    UserRole.SENIOR_FINANCE_APPROVER.value: (
        "requirement.read",
        "purchase.read",
        "purchase.approve",
        "purchase.reject",
        "purchase.approve_senior",
        "po.read",
        "vendor.bank.view",
        "notification.read",
    ),
    UserRole.RECEIVING_OFFICER.value: (
        "po.read",
        "po.receive",
        "discrepancy.raise",
        "notification.read",
    ),
    UserRole.AUDITOR.value: (
        "audit.read",
        "audit.export",
        "vendor.read",
        "vendor.versions.read",
        "requirement.read",
        "quotation.read_all",
        "purchase.read",
        "po.read",
        "category.read",
        "notification.read",
    ),
    UserRole.ADMIN.value: (
        "admin.users.manage",
        "admin.categories.manage",
        "admin.policies.manage",
        "admin.jobs.run",
        "audit.read",
        "audit.export",
        "vendor.read",
        "requirement.read",
        "purchase.read",
        "po.read",
        "category.read",
        "notification.read",
    ),
}

DEFAULT_APPROVAL_BANDS = [
    {"max_amount": "100000.00", "required_approvals": 1, "requires_senior_finance": False},
    {"max_amount": "500000.00", "required_approvals": 2, "requires_senior_finance": False},
    {"max_amount": None, "required_approvals": 2, "requires_senior_finance": True},
]


# ------------------------ Core (Seeds VPCM roles, permissions & role-permission mappings) || Used by: services/admin_service.py, rbac.py:sync_user_roles
def ensure_rbac_seeded(db: Session) -> None:
    existing_roles = {r.name: r for r in db.scalars(select(Role)).all()}
    existing_perms = {p.code: p for p in db.scalars(select(Permission)).all()}

    for role_name, perm_codes in ROLE_PERMISSIONS.items():
        role = existing_roles.get(role_name)
        if role is None:
            role = Role(name=role_name, description=ROLE_DESCRIPTIONS.get(role_name))
            db.add(role)
            db.flush()
            existing_roles[role_name] = role

        current_role_perm_ids = set(
            db.scalars(
                select(RolePermission.permission_id).where(RolePermission.role_id == role.id)
            ).all()
        )
        for code in perm_codes:
            perm = existing_perms.get(code)
            if perm is None:
                perm = Permission(code=code, description=code.replace(".", " ").title())
                db.add(perm)
                db.flush()
                existing_perms[code] = perm
            if perm.id not in current_role_perm_ids:
                db.add(RolePermission(role_id=role.id, permission_id=perm.id))

    if db.scalar(select(ApprovalPolicy.id)) is None:
        db.add(
            ApprovalPolicy(
                version=1,
                bands=DEFAULT_APPROVAL_BANDS,
                updated_by=None,
            )
        )
    db.flush()


# ------------------------ Core (Returns effective role names for a User) || Used by: core/permissions.py, services/admin_service.py, services/auth_service.py, services/quotation_service.py (+more)
def get_user_role_names(db: Session, user: User) -> set[str]:
    names = {user.role} if user.role else set()
    linked = db.scalars(
        select(Role.name)
        .join(UserRoleLink, UserRoleLink.role_id == Role.id)
        .where(UserRoleLink.user_id == user.id)
    ).all()
    names.update(linked)
    return names


# ------------------------------------------ Core (Resolves union of RBAC permissions for a User) || Used by: core/permissions.py
def get_user_permissions(db: Session, user: User) -> set[str]:
    role_names = get_user_role_names(db, user)
    perms: set[str] = set()
    for role_name in role_names:
        perms.update(ROLE_PERMISSIONS.get(role_name, ()))
    db_perms = db.scalars(
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(UserRoleLink, UserRoleLink.role_id == RolePermission.role_id)
        .where(UserRoleLink.user_id == user.id)
    ).all()
    perms.update(db_perms)
    return perms


# ------------------------ Core (Syncs user_roles table entries with User.role) || Used by: services/admin_service.py, services/auth_service.py
def sync_user_roles(db: Session, user: User, role_names: Iterable[str]) -> list[str]:
    ensure_rbac_seeded(db)
    cleaned = []
    for r in role_names:
        val = r.value if isinstance(r, UserRole) else str(r)
        if val not in cleaned:
            cleaned.append(val)

    if cleaned:
        user.role = cleaned[0]
    elif user.role:
        cleaned = [user.role]

    roles_by_name = {
        r.name: r for r in db.scalars(select(Role).where(Role.name.in_(cleaned))).all()
    }
    existing_links = db.scalars(
        select(UserRoleLink).where(UserRoleLink.user_id == user.id)
    ).all()
    for link in existing_links:
        db.delete(link)
    db.flush()

    for name in cleaned:
        role_obj = roles_by_name.get(name)
        if role_obj is not None:
            db.add(UserRoleLink(user_id=user.id, role_id=role_obj.id))
    db.flush()
    return cleaned


# ------------------------ Core (Resolves (vendor_id, vendor_role) for vendor OWNER/STAFF) || Used by: services/auth_service.py, services/compliance_service.py, services/quotation_service.py, services/requirement_service.py (+more)
def resolve_vendor_context(db: Session, user: User) -> tuple[int | None, str | None]:
    """Returns (vendor_id, member_role) using vendor_members first, falling back to users.vendor_id."""
    member = db.scalar(select(VendorMember).where(VendorMember.user_id == user.id))
    if member is not None:
        if not member.is_active:
            return None, None
        return member.vendor_id, member.member_role
    if user.vendor_id is not None:
        return user.vendor_id, VendorMemberRole.OWNER.value
    return None, None


# ------------------------ Core (Computes approval tier from default/custom thresholds) || Used by: core/rbac.py (approval helper)
def get_approval_requirement_for_amount(
    db: Session, amount: Decimal
) -> tuple[int, int, bool]:
    """Returns (policy_version, required_approvals, requires_senior_finance)."""
    policy = db.scalar(select(ApprovalPolicy).order_by(ApprovalPolicy.version.desc()))
    if policy is None:
        if amount <= Decimal("100000.00"):
            return 1, 1, False
        if amount <= Decimal("500000.00"):
            return 1, 2, False
        return 1, 2, True

    for band in policy.bands:
        max_raw = band.get("max_amount")
        if max_raw is None or amount <= Decimal(str(max_raw)):
            return (
                policy.version,
                int(band["required_approvals"]),
                bool(band.get("requires_senior_finance", False)),
            )
    return policy.version, 2, True
