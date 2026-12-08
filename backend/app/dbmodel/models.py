from datetime import date, datetime
from decimal import Decimal
from typing import Any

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

from app.dbmodel.base import Base, JSONNVarchar, UTCDateTime, utc_now
from app.dbmodel.enums import (
    PurchaseStatus,
    QuotationStatus,
    RequirementStatus,
    VendorStatus,
)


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
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    vendor: Mapped["Vendor | None"] = relationship(
        "Vendor", foreign_keys=[vendor_id], back_populates="users"
    )

    __table_args__ = (
        CheckConstraint(
            "approval_limit IS NULL OR approval_limit >= 0",
            name="ck_users_approval_limit_non_neg",
        ),
    )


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
    bank_account_number: Mapped[str | None] = mapped_column(String(20), nullable=True)

    declaration_accepted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    declaration_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    declaration_accepted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    status: Mapped[str] = mapped_column(
        String(30), default=VendorStatus.DRAFT.value, nullable=False, index=True
    )
    verifier_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    review_comment: Mapped[str | None] = mapped_column(String(1000), nullable=True)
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


class VendorVersion(Base):
    __tablename__ = "vendor_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONNVarchar, nullable=False)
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
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False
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
    criteria: Mapped[list["EvaluationCriterion"]] = relationship(
        "EvaluationCriterion", back_populates="requirement"
    )
    invitations: Mapped[list["Invitation"]] = relationship(
        "Invitation", back_populates="requirement"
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
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    requirement: Mapped["Requirement"] = relationship("Requirement", back_populates="invitations")
    vendor: Mapped["Vendor"] = relationship("Vendor")
    quotation: Mapped["Quotation | None"] = relationship(
        "Quotation", back_populates="invitation", uselist=False
    )

    __table_args__ = (
        UniqueConstraint("requirement_id", "vendor_id", name="uq_invitations_req_vendor"),
    )


class Quotation(Base):
    __tablename__ = "quotations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invitation_id: Mapped[int] = mapped_column(
        ForeignKey("invitations.id"), unique=True, nullable=False
    )
    requirement_id: Mapped[int] = mapped_column(
        ForeignKey("requirements.id"), nullable=False, index=True
    )
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), nullable=False, index=True)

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
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    invitation: Mapped["Invitation"] = relationship("Invitation", back_populates="quotation")
    vendor: Mapped["Vendor"] = relationship("Vendor")
    scores: Mapped[list["QuotationScore"]] = relationship(
        "QuotationScore", back_populates="quotation"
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
        UniqueConstraint("quotation_id", "criterion_id", name="uq_scores_quote_criterion"),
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
    approver_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    comment: Mapped[str] = mapped_column(String(1000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    purchase: Mapped["Purchase"] = relationship("Purchase", back_populates="approvals")
    approver: Mapped["User"] = relationship("User")

    __table_args__ = (
        UniqueConstraint("purchase_id", "approver_id", name="uq_approvals_purchase_approver"),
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

    issued_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    purchase: Mapped["Purchase"] = relationship("Purchase", back_populates="purchase_order")
    vendor: Mapped["Vendor"] = relationship("Vendor")

    __table_args__ = (
        CheckConstraint("unit_price > 0", name="ck_po_unit_price_pos"),
        CheckConstraint("quantity > 0", name="ck_po_quantity_pos"),
        CheckConstraint("total_amount > 0", name="ck_po_total_amount_pos"),
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONNVarchar, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utc_now, nullable=False, index=True
    )

    __table_args__ = (
        CheckConstraint(
            "details IS NULL OR ISJSON(details) = 1",
            name="ck_audit_logs_details_json",
        ),
    )