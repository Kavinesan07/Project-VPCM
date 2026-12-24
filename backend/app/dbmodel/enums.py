import enum


class UserRole(str, enum.Enum):
    VENDOR = "VENDOR"
    VERIFICATION_OFFICER = "VERIFICATION_OFFICER"
    COMPLIANCE_MANAGER = "COMPLIANCE_MANAGER"
    PROCUREMENT_OFFICER = "PROCUREMENT_OFFICER"
    EVALUATOR = "EVALUATOR"
    APPROVER = "APPROVER"
    SENIOR_FINANCE_APPROVER = "SENIOR_FINANCE_APPROVER"
    RECEIVING_OFFICER = "RECEIVING_OFFICER"
    AUDITOR = "AUDITOR"
    ADMIN = "ADMIN"


class VendorMemberRole(str, enum.Enum):
    OWNER = "OWNER"
    STAFF = "STAFF"


class OrganizationType(str, enum.Enum):
    SOLE_PROPRIETOR = "SOLE_PROPRIETOR"
    PARTNERSHIP = "PARTNERSHIP"
    PRIVATE_LIMITED = "PRIVATE_LIMITED"
    PUBLIC_LIMITED = "PUBLIC_LIMITED"


class VendorStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    UNDER_VERIFICATION = "UNDER_VERIFICATION"
    PENDING_COMPLIANCE_DECISION = "PENDING_COMPLIANCE_DECISION"
    NEEDS_CORRECTION = "NEEDS_CORRECTION"
    APPROVED = "APPROVED"
    ACTIVE = "ACTIVE"
    RESTRICTED = "RESTRICTED"
    SUSPENDED = "SUSPENDED"
    REJECTED = "REJECTED"


class ComplianceRecommendationDecision(str, enum.Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"


class ComplianceFinalDecision(str, enum.Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    RETURN_TO_VERIFIER = "RETURN_TO_VERIFIER"


class ChangeRequestType(str, enum.Enum):
    PROFILE = "PROFILE"
    BANK = "BANK"


class ChangeRequestStatus(str, enum.Enum):
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    PENDING_COMPLIANCE = "PENDING_COMPLIANCE"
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
    SUPERSEDED = "SUPERSEDED"


class PurchaseStatus(str, enum.Enum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class ApprovalDecision(str, enum.Enum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class PurchaseOrderStatus(str, enum.Enum):
    ISSUED = "ISSUED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    FULLY_RECEIVED = "FULLY_RECEIVED"
    CLOSED = "CLOSED"
    CANCELLED = "CANCELLED"


class DiscrepancyType(str, enum.Enum):
    SHORT = "SHORT"
    WRONG_ITEM = "WRONG_ITEM"
    DAMAGED = "DAMAGED"


class DiscrepancyStatus(str, enum.Enum):
    OPEN = "OPEN"
    RESOLVED = "RESOLVED"


class DiscrepancyResolution(str, enum.Enum):
    REPLACEMENT_EXPECTED = "REPLACEMENT_EXPECTED"
    WRITTEN_OFF = "WRITTEN_OFF"
    CREDIT_AGREED = "CREDIT_AGREED"
