import enum


class UserRole(str, enum.Enum):
    VENDOR = "VENDOR"
    VERIFICATION_OFFICER = "VERIFICATION_OFFICER"
    PROCUREMENT_OFFICER = "PROCUREMENT_OFFICER"
    APPROVER = "APPROVER"
    ADMIN = "ADMIN"


class OrganizationType(str, enum.Enum):
    SOLE_PROPRIETOR = "SOLE_PROPRIETOR"
    PARTNERSHIP = "PARTNERSHIP"
    PRIVATE_LIMITED = "PRIVATE_LIMITED"
    PUBLIC_LIMITED = "PUBLIC_LIMITED"


class VendorStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    UNDER_VERIFICATION = "UNDER_VERIFICATION"
    NEEDS_CORRECTION = "NEEDS_CORRECTION"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class DocumentType(str, enum.Enum):
    REGISTRATION_CERTIFICATE = "REGISTRATION_CERTIFICATE"
    TAX_CERTIFICATE = "TAX_CERTIFICATE"
    BANK_PROOF = "BANK_PROOF"


class DocumentDecision(str, enum.Enum):
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"


class UnitOfMeasure(str, enum.Enum):
    EACH = "EACH"
    BOX = "BOX"
    KG = "KG"
    LITRE = "LITRE"
    HOUR = "HOUR"


class CriterionType(str, enum.Enum):
    PRICE = "PRICE"
    MANUAL = "MANUAL"


class RequirementStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    UNDER_EVALUATION = "UNDER_EVALUATION"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    ORDERED = "ORDERED"
    CANCELLED = "CANCELLED"


class QuotationStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"


class PurchaseStatus(str, enum.Enum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class ApprovalDecision(str, enum.Enum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"