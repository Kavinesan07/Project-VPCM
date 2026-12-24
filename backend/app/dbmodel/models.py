from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.dbmodel.base import Base, JSONNVarchar, UTCDateTime, utc_now
from app.dbmodel.enums import (
    ChangeRequestStatus,
    DiscrepancyStatus,
    PurchaseOrderStatus,
    PurchaseStatus,
    QuotationStatus,
    RequirementStatus,
    VendorMemberRole,
    VendorStatus,
)
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(200), nullable=True)

    permissions: Mapped[list["Permission"]] = relationship(
        "Permission",
        secondary="role_permissions",
        back_populates="roles",
    )


class Permission(Base):
    __tablename__ = "permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(200), nullable=True)

    roles: Mapped[list["Role"]] = relationship(
        "Role",
        secondary="role_permissions",
        back_populates="permissions",
    )


class RolePermission(Base):
    __tablename__ = "role_permissions"

    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"), primary_key=True)
    permission_id: Mapped[int] = mapped_column(ForeignKey("permissions.id"), primary_key=True)


class UserRoleLink(Base):
    __tablename__ = "user_roles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    role: Mapped[str] = mapped_column(String(30), nullable=False)

    vendor_id: Mapped[int | None] = mapped_column(
        ForeignKey("vendors.id", use_alter=True, name="fk_users_vendor_id"),
        nullable=True,
    )
    approval_limit: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    vendor: Mapped["Vendor | None"] = relationship(
        "Vendor", foreign_keys=[vendor_id], back_populates="users"
    )
    roles: Mapped[list["Role"]] = relationship("Role", secondary="user_roles")
    member_links: Mapped[list["VendorMember"]] = relationship(
        "VendorMember", back_populates="user"
    )

    __table_args__ = (
        CheckConstraint(
            "approval_limit IS NULL OR approval_limit >= 0",
            name="ck_users_approval_limit_non_neg",
        ),
    )


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    family_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    replaced_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("refresh_tokens.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class EmailVerificationToken(Base):
    __tablename__ = "email_verification_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class Vendor(Base):
    __tablename__ = "vendors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    legal_name: Mapped[str] = mapped_column(String(200), nullable=False)
    registration_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    tax_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    organization_type: Mapped[str | None] = mapped_column(String(30), nullable=True)

    address_line: Mapped[str | None] = mapped_column(String(200), nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    contact_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    business_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)

    bank_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    bank_account_number: Mapped[str | None] = mapped_column(String(500), nullable=True)
    bank_account_last4: Mapped[str | None] = mapped_column(String(4), nullable=True)

    declaration_accepted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    declaration_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    declaration_accepted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    status: Mapped[str] = mapped_column(
        String(40), default=VendorStatus.DRAFT.value, nullable=False, index=True
    )
    verifier_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    review_comment: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    compliance_recommendation: Mapped[str | None] = mapped_column(String(20), nullable=True)
    compliance_recommended_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    compliance_recommended_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    compliance_manager_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    compliance_comment: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    compliance_decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    status_reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    status_changed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    users: Mapped[list["User"]] = relationship(
        "User", foreign_keys=[User.vendor_id], back_populates="vendor"
    )
    members: Mapped[list["VendorMember"]] = relationship(
        "VendorMember", back_populates="vendor"
    )
    verifier: Mapped["User | None"] = relationship("User", foreign_keys=[verifier_id])
    documents: Mapped[list["VendorDocument"]] = relationship(
        "VendorDocument", back_populates="vendor"
    )
    versions: Mapped[list["VendorVersion"]] = relationship(
        "VendorVersion", back_populates="vendor"
    )

    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_vendors_version_pos"),
        Index(
            "uq_vendors_registration_number",
            "registration_number",
            unique=True,
            mssql_where=text("registration_number IS NOT NULL"),
        ),
        Index(
            "uq_vendors_tax_id",
            "tax_id",
            unique=True,
            mssql_where=text("tax_id IS NOT NULL"),
        ),
    )


class VendorMember(Base):
    __tablename__ = "vendor_members"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    member_role: Mapped[str] = mapped_column(
        String(20), default=VendorMemberRole.OWNER.value, nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    vendor: Mapped["Vendor"] = relationship("Vendor", back_populates="members")
    user: Mapped["User"] = relationship("User", back_populates="member_links")


class VendorMemberInvite(Base):
    __tablename__ = "vendor_member_invites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    member_role: Mapped[str] = mapped_column(
        String(20), default=VendorMemberRole.STAFF.value, nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    invited_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class VendorChangeRequest(Base):
    __tablename__ = "vendor_change_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), nullable=False, index=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    change_type: Mapped[str] = mapped_column(String(20), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONNVarchar, nullable=False)
    previous_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONNVarchar, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), default=ChangeRequestStatus.PENDING_VERIFICATION.value, nullable=False
    )
    bank_proof_document_id: Mapped[int | None] = mapped_column(
        ForeignKey("vendor_documents.id"), nullable=True
    )
    verifier_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    verifier_comment: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    compliance_manager_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    compliance_comment: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint("ISJSON(payload) = 1", name="ck_vcr_payload_json"),
        CheckConstraint("ISJSON(previous_snapshot) = 1", name="ck_vcr_prev_json"),
    )


class VendorVersion(Base):
    __tablename__ = "vendor_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONNVarchar, nullable=False)
    change_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    changed_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    vendor: Mapped["Vendor"] = relationship("Vendor", back_populates="versions")

    __table_args__ = (
        UniqueConstraint("vendor_id", "version_number", name="uq_vendor_versions_num"),
        CheckConstraint("version_number >= 1", name="ck_vendor_versions_num_pos"),
        CheckConstraint("ISJSON(snapshot) = 1", name="ck_vendor_versions_snapshot_json"),
    )


class VendorDocument(Base):
    __tablename__ = "vendor_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), nullable=False, index=True)
    document_type: Mapped[str] = mapped_column(String(40), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expires_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    expiry_warned_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    decision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    decision_comment: Mapped[str | None] = mapped_column(String(500), nullable=True)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    vendor: Mapped["Vendor"] = relationship("Vendor", back_populates="documents")

    __table_args__ = (
        CheckConstraint(
            "file_size > 0 AND file_size <= 5242880",
            name="ck_vendor_documents_file_size",
        ),
        Index(
            "uq_vendor_documents_current",
            "vendor_id",
            "document_type",
            unique=True,
            mssql_where=text("is_current = 1"),
        ),
    )


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    over_delivery_tolerance_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), default=Decimal("0.00"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "over_delivery_tolerance_pct >= 0 AND over_delivery_tolerance_pct <= 5",
            name="ck_categories_tolerance_range",
        ),
    )


class Requirement(Base):
    __tablename__ = "requirements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)

    quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unit_of_measure: Mapped[str | None] = mapped_column(String(20), nullable=True)
    estimated_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    estimated_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)

    specifications: Mapped[str | None] = mapped_column(String(3000), nullable=True)
    delivery_location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    quotation_deadline: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    delivery_target: Mapped[date | None] = mapped_column(Date, nullable=True)

    status: Mapped[str] = mapped_column(
        String(30), default=RequirementStatus.DRAFT.value, nullable=False, index=True
    )
    cancel_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    category: Mapped["Category"] = relationship("Category")
    owner: Mapped["User"] = relationship("User", foreign_keys=[created_by])
    items: Mapped[list["RequirementItem"]] = relationship(
        "RequirementItem", back_populates="requirement"
    )
    criteria: Mapped[list["EvaluationCriterion"]] = relationship(
        "EvaluationCriterion", back_populates="requirement"
    )
    invitations: Mapped[list["Invitation"]] = relationship(
        "Invitation", back_populates="requirement"
    )
    evaluators: Mapped[list["RequirementEvaluator"]] = relationship(
        "RequirementEvaluator", back_populates="requirement"
    )
    versions: Mapped[list["RequirementVersion"]] = relationship(
        "RequirementVersion", back_populates="requirement"
    )

    __table_args__ = (
        CheckConstraint(
            "quantity IS NULL OR (quantity >= 1 AND quantity <= 100000)",
            name="ck_requirements_quantity",
        ),
        CheckConstraint(
            "estimated_unit_price IS NULL OR estimated_unit_price > 0",
            name="ck_requirements_est_unit_price_pos",
        ),
        CheckConstraint(
            "estimated_total IS NULL OR estimated_total > 0",
            name="ck_requirements_est_total_pos",
        ),
        CheckConstraint("version >= 1", name="ck_requirements_version_pos"),
    )


class RequirementItem(Base):
    __tablename__ = "requirement_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requirement_id: Mapped[int] = mapped_column(
        ForeignKey("requirements.id"), nullable=False, index=True
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_of_measure: Mapped[str] = mapped_column(String(20), nullable=False)
    estimated_unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    estimated_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    requirement: Mapped["Requirement"] = relationship("Requirement", back_populates="items")

    __table_args__ = (
        UniqueConstraint("requirement_id", "line_number", name="uq_req_items_line"),
        CheckConstraint("quantity >= 1 AND quantity <= 100000", name="ck_req_items_qty"),
        CheckConstraint("estimated_unit_price > 0", name="ck_req_items_unit_price_pos"),
        CheckConstraint("estimated_total > 0", name="ck_req_items_total_pos"),
    )


class RequirementVersion(Base):
    __tablename__ = "requirement_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requirement_id: Mapped[int] = mapped_column(
        ForeignKey("requirements.id"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONNVarchar, nullable=False)
    change_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    changed_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    requirement: Mapped["Requirement"] = relationship("Requirement", back_populates="versions")

    __table_args__ = (
        UniqueConstraint("requirement_id", "version_number", name="uq_req_versions_num"),
        CheckConstraint("version_number >= 1", name="ck_req_versions_num_pos"),
        CheckConstraint("ISJSON(snapshot) = 1", name="ck_req_versions_snapshot_json"),
    )


class RequirementEvaluator(Base):
    __tablename__ = "requirement_evaluators"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requirement_id: Mapped[int] = mapped_column(
        ForeignKey("requirements.id"), nullable=False, index=True
    )
    evaluator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    assigned_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    requirement: Mapped["Requirement"] = relationship("Requirement", back_populates="evaluators")
    evaluator: Mapped["User"] = relationship("User", foreign_keys=[evaluator_id])

    __table_args__ = (
        UniqueConstraint("requirement_id", "evaluator_id", name="uq_req_evaluators"),
    )


class ConflictDeclaration(Base):
    __tablename__ = "conflict_declarations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requirement_id: Mapped[int] = mapped_column(
        ForeignKey("requirements.id"), nullable=False, index=True
    )
    evaluator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    has_conflict: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    conflicted_vendor_ids: Mapped[list[int]] = mapped_column(JSONNVarchar, nullable=False)
    statement_confirmed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint("ISJSON(conflicted_vendor_ids) = 1", name="ck_conflict_vendors_json"),
    )


class EvaluationSubmission(Base):
    __tablename__ = "evaluation_submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requirement_id: Mapped[int] = mapped_column(
        ForeignKey("requirements.id"), nullable=False, index=True
    )
    evaluator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("requirement_id", "evaluator_id", name="uq_eval_submissions"),
    )


class EvaluationCriterion(Base):
    __tablename__ = "evaluation_criteria"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requirement_id: Mapped[int] = mapped_column(
        ForeignKey("requirements.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    criterion_type: Mapped[str] = mapped_column(String(20), nullable=False)
    weight: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    requirement: Mapped["Requirement"] = relationship("Requirement", back_populates="criteria")

    __table_args__ = (
        CheckConstraint("weight >= 1 AND weight <= 100", name="ck_criteria_weight_range"),
        UniqueConstraint("requirement_id", "name", name="uq_criteria_req_name"),
    )


class Invitation(Base):
    __tablename__ = "invitations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requirement_id: Mapped[int] = mapped_column(
        ForeignKey("requirements.id"), nullable=False, index=True
    )
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), nullable=False, index=True)
    invited_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    is_withdrawn: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    deadline_reminded_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    requirement: Mapped["Requirement"] = relationship("Requirement", back_populates="invitations")
    vendor: Mapped["Vendor"] = relationship("Vendor")
    quotations: Mapped[list["Quotation"]] = relationship(
        "Quotation", back_populates="invitation"
    )

    __table_args__ = (
        UniqueConstraint("requirement_id", "vendor_id", name="uq_invitations_req_vendor"),
    )


class Quotation(Base):
    __tablename__ = "quotations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invitation_id: Mapped[int] = mapped_column(
        ForeignKey("invitations.id"), nullable=False, index=True
    )
    requirement_id: Mapped[int] = mapped_column(
        ForeignKey("requirements.id"), nullable=False, index=True
    )
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), nullable=False, index=True)

    revision_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    parent_quotation_id: Mapped[int | None] = mapped_column(
        ForeignKey("quotations.id"), nullable=True
    )

    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    total_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False)
    valid_until: Mapped[date] = mapped_column(Date, nullable=False)
    technical_response: Mapped[str] = mapped_column(String(3000), nullable=False)

    supporting_original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    supporting_stored_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    supporting_content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    supporting_file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)

    status: Mapped[str] = mapped_column(
        String(20), default=QuotationStatus.DRAFT.value, nullable=False
    )
    price_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    weighted_total: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)

    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    superseded_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    invitation: Mapped["Invitation"] = relationship("Invitation", back_populates="quotations")
    vendor: Mapped["Vendor"] = relationship("Vendor")
    items: Mapped[list["QuotationItem"]] = relationship(
        "QuotationItem", back_populates="quotation"
    )
    scores: Mapped[list["QuotationScore"]] = relationship(
        "QuotationScore", back_populates="quotation"
    )
    versions: Mapped[list["QuotationVersion"]] = relationship(
        "QuotationVersion", back_populates="quotation"
    )

    __table_args__ = (
        CheckConstraint(
            "unit_price > 0 AND unit_price <= 9999999.99",
            name="ck_quotations_unit_price",
        ),
        CheckConstraint("quantity > 0", name="ck_quotations_quantity_pos"),
        CheckConstraint("total_price > 0", name="ck_quotations_total_price_pos"),
        CheckConstraint(
            "lead_time_days >= 1 AND lead_time_days <= 365",
            name="ck_quotations_lead_time",
        ),
        CheckConstraint(
            "supporting_file_size IS NULL OR (supporting_file_size > 0 AND supporting_file_size <= 5242880)",
            name="ck_quotations_file_size",
        ),
        Index(
            "uq_quotations_active_invitation",
            "invitation_id",
            unique=True,
            mssql_where=text("status <> 'SUPERSEDED'"),
        ),
    )


class QuotationItem(Base):
    __tablename__ = "quotation_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    quotation_id: Mapped[int] = mapped_column(
        ForeignKey("quotations.id"), nullable=False, index=True
    )
    requirement_item_id: Mapped[int] = mapped_column(
        ForeignKey("requirement_items.id"), nullable=False
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    quotation: Mapped["Quotation"] = relationship("Quotation", back_populates="items")
    requirement_item: Mapped["RequirementItem"] = relationship("RequirementItem")

    __table_args__ = (
        UniqueConstraint("quotation_id", "requirement_item_id", name="uq_quote_items_req_item"),
        CheckConstraint("unit_price > 0 AND unit_price <= 9999999.99", name="ck_qi_unit_price"),
        CheckConstraint("quantity > 0", name="ck_qi_qty_pos"),
        CheckConstraint("line_total > 0", name="ck_qi_total_pos"),
    )


class QuotationVersion(Base):
    __tablename__ = "quotation_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    quotation_id: Mapped[int] = mapped_column(
        ForeignKey("quotations.id"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONNVarchar, nullable=False)
    change_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    changed_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    quotation: Mapped["Quotation"] = relationship("Quotation", back_populates="versions")

    __table_args__ = (
        UniqueConstraint("quotation_id", "version_number", name="uq_quote_versions_num"),
        CheckConstraint("version_number >= 1", name="ck_quote_versions_num_pos"),
        CheckConstraint("ISJSON(snapshot) = 1", name="ck_quote_versions_snapshot_json"),
    )


class QuotationScore(Base):
    __tablename__ = "quotation_scores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    quotation_id: Mapped[int] = mapped_column(
        ForeignKey("quotations.id"), nullable=False, index=True
    )
    criterion_id: Mapped[int] = mapped_column(
        ForeignKey("evaluation_criteria.id"), nullable=False
    )
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    justification: Mapped[str] = mapped_column(String(500), nullable=False)
    scored_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    quotation: Mapped["Quotation"] = relationship("Quotation", back_populates="scores")
    criterion: Mapped["EvaluationCriterion"] = relationship("EvaluationCriterion")

    __table_args__ = (
        CheckConstraint("score >= 0 AND score <= 10", name="ck_quotation_scores_range"),
        UniqueConstraint(
            "quotation_id", "criterion_id", "scored_by", name="uq_scores_quote_criterion_scorer"
        ),
    )


class ApprovalPolicy(Base):
    __tablename__ = "approval_policies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    bands: Mapped[list[dict[str, Any]]] = mapped_column(JSONNVarchar, nullable=False)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_approval_policy_ver_pos"),
        CheckConstraint("ISJSON(bands) = 1", name="ck_approval_policy_bands_json"),
    )


class Purchase(Base):
    __tablename__ = "purchases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requirement_id: Mapped[int] = mapped_column(
        ForeignKey("requirements.id"), nullable=False, index=True
    )
    quotation_id: Mapped[int] = mapped_column(ForeignKey("quotations.id"), nullable=False)
    recommended_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    recommendation_reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    required_approvals: Mapped[int] = mapped_column(Integer, nullable=False)
    approval_policy_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    approval_round: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    requires_senior_finance: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), default=PurchaseStatus.PENDING_APPROVAL.value, nullable=False, index=True
    )

    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    requirement: Mapped["Requirement"] = relationship("Requirement")
    quotation: Mapped["Quotation"] = relationship("Quotation")
    approvals: Mapped[list["PurchaseApproval"]] = relationship(
        "PurchaseApproval", back_populates="purchase"
    )
    purchase_order: Mapped["PurchaseOrder | None"] = relationship(
        "PurchaseOrder", back_populates="purchase", uselist=False
    )

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_purchases_amount_pos"),
        CheckConstraint("required_approvals >= 1", name="ck_purchases_req_approvals"),
        UniqueConstraint("requirement_id", "quotation_id", name="uq_purchases_req_quote"),
    )


class PurchaseApproval(Base):
    __tablename__ = "purchase_approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_id: Mapped[int] = mapped_column(
        ForeignKey("purchases.id"), nullable=False, index=True
    )
    approval_round: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    approver_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    comment: Mapped[str] = mapped_column(String(1000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    purchase: Mapped["Purchase"] = relationship("Purchase", back_populates="approvals")
    approver: Mapped["User"] = relationship("User")

    __table_args__ = (
        UniqueConstraint(
            "purchase_id",
            "approval_round",
            "approver_id",
            name="uq_approvals_purchase_round_approver",
        ),
    )


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    purchase_id: Mapped[int] = mapped_column(
        ForeignKey("purchases.id"), unique=True, nullable=False
    )
    requirement_id: Mapped[int] = mapped_column(ForeignKey("requirements.id"), nullable=False)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), nullable=False, index=True)

    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    delivery_location: Mapped[str] = mapped_column(String(200), nullable=False)
    delivery_target: Mapped[date] = mapped_column(Date, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    status: Mapped[str] = mapped_column(
        String(30), default=PurchaseOrderStatus.ISSUED.value, nullable=False, index=True
    )
    receiving_officer_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    acknowledged_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    issued_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    purchase: Mapped["Purchase"] = relationship("Purchase", back_populates="purchase_order")
    vendor: Mapped["Vendor"] = relationship("Vendor")
    items: Mapped[list["PurchaseOrderItem"]] = relationship(
        "PurchaseOrderItem", back_populates="purchase_order"
    )
    receipts: Mapped[list["POReceipt"]] = relationship(
        "POReceipt", back_populates="purchase_order"
    )
    discrepancies: Mapped[list["PODiscrepancy"]] = relationship(
        "PODiscrepancy", back_populates="purchase_order"
    )
    performance: Mapped["VendorPerformance | None"] = relationship(
        "VendorPerformance", back_populates="purchase_order", uselist=False
    )

    __table_args__ = (
        CheckConstraint("unit_price > 0", name="ck_po_unit_price_pos"),
        CheckConstraint("quantity > 0", name="ck_po_quantity_pos"),
        CheckConstraint("total_amount > 0", name="ck_po_total_amount_pos"),
    )


class PurchaseOrderItem(Base):
    __tablename__ = "purchase_order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_orders.id"), nullable=False, index=True
    )
    requirement_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("requirement_items.id"), nullable=True
    )
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    ordered_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    purchase_order: Mapped["PurchaseOrder"] = relationship("PurchaseOrder", back_populates="items")

    __table_args__ = (
        CheckConstraint("unit_price > 0", name="ck_poi_unit_price_pos"),
        CheckConstraint("ordered_qty > 0", name="ck_poi_qty_pos"),
        CheckConstraint("total_amount > 0", name="ck_poi_total_pos"),
    )


class POReceipt(Base):
    __tablename__ = "po_receipts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_orders.id"), nullable=False, index=True
    )
    received_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    received_on: Mapped[date] = mapped_column(Date, nullable=False)
    delivery_note_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    evidence_original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    evidence_stored_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    evidence_content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    evidence_file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    purchase_order: Mapped["PurchaseOrder"] = relationship(
        "PurchaseOrder", back_populates="receipts"
    )
    items: Mapped[list["POReceiptItem"]] = relationship(
        "POReceiptItem", back_populates="receipt"
    )


class POReceiptItem(Base):
    __tablename__ = "po_receipt_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    receipt_id: Mapped[int] = mapped_column(
        ForeignKey("po_receipts.id"), nullable=False, index=True
    )
    po_item_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_order_items.id"), nullable=False
    )
    received_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    accepted_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    rejected_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    damaged_qty: Mapped[int] = mapped_column(Integer, nullable=False)

    receipt: Mapped["POReceipt"] = relationship("POReceipt", back_populates="items")

    __table_args__ = (
        CheckConstraint("received_qty >= 0", name="ck_pri_received_non_neg"),
        CheckConstraint("accepted_qty >= 0", name="ck_pri_accepted_non_neg"),
        CheckConstraint("rejected_qty >= 0", name="ck_pri_rejected_non_neg"),
        CheckConstraint("damaged_qty >= 0", name="ck_pri_damaged_non_neg"),
        CheckConstraint(
            "accepted_qty + rejected_qty + damaged_qty = received_qty",
            name="ck_pri_qty_balance",
        ),
    )


class PODiscrepancy(Base):
    __tablename__ = "po_discrepancies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_orders.id"), nullable=False, index=True
    )
    receipt_id: Mapped[int | None] = mapped_column(ForeignKey("po_receipts.id"), nullable=True)
    po_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("purchase_order_items.id"), nullable=True
    )
    discrepancy_type: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str] = mapped_column(String(1000), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default=DiscrepancyStatus.OPEN.value, nullable=False
    )
    resolution: Mapped[str | None] = mapped_column(String(30), nullable=True)
    resolution_comment: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    credit_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    written_off_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    raised_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    purchase_order: Mapped["PurchaseOrder"] = relationship(
        "PurchaseOrder", back_populates="discrepancies"
    )


class VendorPerformance(Base):
    __tablename__ = "vendor_performances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_orders.id"), unique=True, nullable=False
    )
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), nullable=False, index=True)
    on_time: Mapped[bool] = mapped_column(Boolean, nullable=False)
    quality_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    discrepancy_count: Mapped[int] = mapped_column(Integer, nullable=False)
    officer_rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    officer_comment: Mapped[str | None] = mapped_column(String(500), nullable=True)
    rated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    rated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    purchase_order: Mapped["PurchaseOrder"] = relationship(
        "PurchaseOrder", back_populates="performance"
    )

    __table_args__ = (
        CheckConstraint(
            "officer_rating IS NULL OR (officer_rating >= 1 AND officer_rating <= 5)",
            name="ck_vp_rating_range",
        ),
    )


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONNVarchar, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utc_now, nullable=False, index=True
    )

    __table_args__ = (
        CheckConstraint(
            "details IS NULL OR ISJSON(details) = 1",
            name="ck_audit_logs_details_json",
        ),
    )
