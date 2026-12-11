from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.jurisdiction import (
    ALLOWED_DOCUMENT_TYPES,
    MAX_DOCUMENT_BYTES,
    mask_bank_account,
)
from app.dbmodel.base import utc_now
from app.dbmodel.enums import DocumentDecision, DocumentType, UserRole, VendorStatus
from app.dbmodel.models import AuditLog, User, Vendor, VendorDocument, VendorVersion
from app.schemas.vendor import (
    DocumentDecisionRequest,
    VendorOut,
    VendorPatchRequest,
    VerificationApproveRequest,
    VerificationCommentRequest,
)

# Explicit state machine (§6)
VENDOR_TRANSITIONS: dict[tuple[str, str], str] = {
    (VendorStatus.DRAFT.value, "submit"): VendorStatus.SUBMITTED.value,
    (VendorStatus.NEEDS_CORRECTION.value, "submit"): VendorStatus.UNDER_VERIFICATION.value,
    (VendorStatus.SUBMITTED.value, "start-verification"): VendorStatus.UNDER_VERIFICATION.value,
    (VendorStatus.UNDER_VERIFICATION.value, "return"): VendorStatus.NEEDS_CORRECTION.value,
    (VendorStatus.UNDER_VERIFICATION.value, "approve"): VendorStatus.APPROVED.value,
    (VendorStatus.UNDER_VERIFICATION.value, "reject"): VendorStatus.REJECTED.value,
}

EDITABLE_VENDOR_STATUSES = {
    VendorStatus.DRAFT.value,
    VendorStatus.NEEDS_CORRECTION.value,
}

REQUIRED_PROFILE_FIELDS = [
    ("legal_name", "Legal name is required."),
    ("registration_number", "Registration number is required."),
    ("tax_id", "Tax ID is required."),
    ("organization_type", "Organization type is required."),
    ("address_line", "Address line is required."),
    ("city", "City is required."),
    ("contact_name", "Contact name is required."),
    ("business_email", "Business email is required."),
    ("phone", "Phone number is required."),
    ("bank_name", "Bank name is required."),
    ("bank_account_number", "Bank account number is required."),
]


def _build_snapshot(vendor: Vendor) -> dict[str, Any]:
    return {
        "legal_name": vendor.legal_name,
        "registration_number": vendor.registration_number,
        "tax_id": vendor.tax_id,
        "organization_type": vendor.organization_type,
        "address_line": vendor.address_line,
        "city": vendor.city,
        "contact_name": vendor.contact_name,
        "business_email": vendor.business_email,
        "phone": vendor.phone,
        "bank_name": vendor.bank_name,
        "bank_account_number": mask_bank_account(vendor.bank_account_number),
        "declaration_accepted": vendor.declaration_accepted,
        "declaration_version": vendor.declaration_version,
        "status": vendor.status,
    }


def _current_documents(db: Session, vendor_id: int) -> list[VendorDocument]:
    return list(
        db.scalars(
            select(VendorDocument)
            .where(VendorDocument.vendor_id == vendor_id, VendorDocument.is_current == true())
            .order_by(VendorDocument.document_type.asc())
        ).all()
    )


def _to_vendor_out(db: Session, vendor: Vendor) -> VendorOut:
    docs = _current_documents(db, vendor.id)
    return VendorOut.model_validate(
        {
            **{col: getattr(vendor, col) for col in VendorOut.model_fields if col != "documents"},
            "documents": docs,
        }
    )


def _get_own_vendor(db: Session, user: User) -> Vendor:
    if not user.vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor profile not found.")
    vendor = db.get(Vendor, user.vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor profile not found.")
    return vendor


def _require_assigned_verifier(vendor: Vendor, officer: User) -> None:
    if vendor.status != VendorStatus.UNDER_VERIFICATION.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Vendor cannot be modified while in status {vendor.status}.",
        )
    if vendor.verifier_id != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="This vendor is assigned to another verification officer.",
        )


def get_own_vendor_profile(db: Session, user: User) -> VendorOut:
    vendor = _get_own_vendor(db, user)
    return _to_vendor_out(db, vendor)


def update_own_vendor_profile(db: Session, user: User, payload: VendorPatchRequest) -> VendorOut:
    vendor = _get_own_vendor(db, user)

    if vendor.status not in EDITABLE_VENDOR_STATUSES:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Vendor profile cannot be edited in status {vendor.status}.",
        )

    if payload.version != vendor.version:
        raise AppError(
            status_code=409,
            code="STALE_VERSION",
            message="Vendor profile was changed by someone else. Reload and try again.",
        )

    errors: list[dict[str, str]] = []
    if payload.registration_number is not None:
        dup_reg = db.scalar(
            select(Vendor.id).where(
                Vendor.registration_number == payload.registration_number,
                Vendor.id != vendor.id,
            )
        )
        if dup_reg is not None:
            errors.append(
                {
                    "field": "registration_number",
                    "message": "Registration number is already in use.",
                }
            )

    if payload.tax_id is not None:
        dup_tax = db.scalar(
            select(Vendor.id).where(Vendor.tax_id == payload.tax_id, Vendor.id != vendor.id)
        )
        if dup_tax is not None:
            errors.append({"field": "tax_id", "message": "Tax ID is already in use."})

    if errors:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Profile update failed.",
            details=errors,
        )

    fields_to_update = payload.model_fields_set - {"version"}
    changed_fields: list[str] = []
    for field in fields_to_update:
        value = getattr(payload, field)
        if field == "organization_type" and value is not None:
            value = value.value
        if field == "declaration_accepted":
            if value is True and not vendor.declaration_accepted:
                vendor.declaration_version = "v1"
                vendor.declaration_accepted_at = utc_now()
            elif value is False:
                vendor.declaration_version = None
                vendor.declaration_accepted_at = None
        setattr(vendor, field, value)
        changed_fields.append(field)

    vendor.version += 1
    db.add(
        VendorVersion(
            vendor_id=vendor.id,
            version_number=vendor.version,
            snapshot=_build_snapshot(vendor),
            changed_by=user.id,
        )
    )
    db.add(
        AuditLog(
            actor_id=user.id,
            action="VENDOR_UPDATED",
            entity_type="VENDOR",
            entity_id=str(vendor.id),
            details={"version": vendor.version, "fields": sorted(changed_fields)},
        )
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


def upload_vendor_document(
    db: Session,
    user: User,
    document_type: DocumentType,
    original_filename: str,
    content: bytes,
) -> VendorDocument:
    vendor = _get_own_vendor(db, user)

    if vendor.status not in EDITABLE_VENDOR_STATUSES:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Documents cannot be uploaded while vendor is in status {vendor.status}.",
        )

    ext = Path(original_filename or "").suffix.lower()
    if ext not in ALLOWED_DOCUMENT_TYPES:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Document upload failed.",
            details=[{"field": "file", "message": "Only PDF, PNG, and JPG files are allowed."}],
        )

    if len(content) == 0 or len(content) > MAX_DOCUMENT_BYTES:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Document upload failed.",
            details=[{"field": "file", "message": "File size must be between 1 byte and 5 MB."}],
        )

    content_type, magic_prefix = ALLOWED_DOCUMENT_TYPES[ext]
    if not content.startswith(magic_prefix):
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Document upload failed.",
            details=[{"field": "file", "message": "File content does not match its extension."}],
        )

    upload_dir = Path(settings.UPLOAD_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_filename = f"{uuid4().hex}{ext}"
    file_path = upload_dir / stored_filename
    file_path.write_bytes(content)

    try:
        previous_docs = list(
            db.scalars(
                select(VendorDocument).where(
                    VendorDocument.vendor_id == vendor.id,
                    VendorDocument.document_type == document_type.value,
                    VendorDocument.is_current == true(),
                )
            ).all()
        )
        for prev in previous_docs:
            prev.is_current = False
        db.flush()

        doc = VendorDocument(
            vendor_id=vendor.id,
            document_type=document_type.value,
            original_filename=Path(original_filename).name[:255],
            stored_filename=stored_filename,
            content_type=content_type,
            file_size=len(content),
            is_current=True,
            decision=None,
            decision_comment=None,
            decided_by=None,
            decided_at=None,
            uploaded_by=user.id,
        )
        db.add(doc)
        db.flush()

        db.add(
            AuditLog(
                actor_id=user.id,
                action="DOCUMENT_UPLOADED",
                entity_type="VENDOR_DOCUMENT",
                entity_id=str(doc.id),
                details={"vendor_id": vendor.id, "document_type": doc.document_type},
            )
        )
        db.commit()
        db.refresh(doc)
        return doc
    except Exception:
        db.rollback()
        if file_path.exists():
            file_path.unlink(missing_ok=True)
        raise


def submit_own_vendor_profile(db: Session, user: User) -> VendorOut:
    vendor = _get_own_vendor(db, user)

    target_status = VENDOR_TRANSITIONS.get((vendor.status, "submit"))
    if target_status is None:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Vendor cannot be submitted from status {vendor.status}.",
        )

    errors: list[dict[str, str]] = []
    for field_name, msg in REQUIRED_PROFILE_FIELDS:
        if not getattr(vendor, field_name):
            errors.append({"field": field_name, "message": msg})

    if not vendor.declaration_accepted:
        errors.append({"field": "declaration_accepted", "message": "Declaration must be accepted."})

    current_docs = _current_documents(db, vendor.id)
    present_types = {doc.document_type for doc in current_docs}
    for doc_type in DocumentType:
        if doc_type.value not in present_types:
            errors.append(
                {
                    "field": "documents",
                    "message": f"Missing required document: {doc_type.value}.",
                }
            )

    if errors:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Profile could not be submitted.",
            details=errors,
        )

    from_status = vendor.status
    vendor.status = target_status
    vendor.submitted_at = utc_now()

    db.add(
        AuditLog(
            actor_id=user.id,
            action="VENDOR_SUBMITTED",
            entity_type="VENDOR",
            entity_id=str(vendor.id),
            details={"from_status": from_status, "to_status": target_status},
        )
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


def list_vendors(
    db: Session,
    viewer: User,
    *,
    status: VendorStatus | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    stmt = select(Vendor)
    count_stmt = select(func.count()).select_from(Vendor)

    if viewer.role == UserRole.PROCUREMENT_OFFICER.value:
        stmt = stmt.where(Vendor.status == VendorStatus.APPROVED.value)
        count_stmt = count_stmt.where(Vendor.status == VendorStatus.APPROVED.value)
        if status is not None and status != VendorStatus.APPROVED:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
    elif status is not None:
        stmt = stmt.where(Vendor.status == status.value)
        count_stmt = count_stmt.where(Vendor.status == status.value)

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(Vendor.legal_name.ilike(pattern))
        count_stmt = count_stmt.where(Vendor.legal_name.ilike(pattern))

    total = db.scalar(count_stmt) or 0
    items = list(
        db.scalars(
            stmt.order_by(Vendor.created_at.desc(), Vendor.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def get_vendor_detail(db: Session, viewer: User, vendor_id: int) -> VendorOut:
    if viewer.role == UserRole.VENDOR.value and viewer.vendor_id != vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    if (
        viewer.role == UserRole.PROCUREMENT_OFFICER.value
        and vendor.status != VendorStatus.APPROVED.value
    ):
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    return _to_vendor_out(db, vendor)


def list_vendor_versions(db: Session, viewer: User, vendor_id: int) -> list[VendorVersion]:
    if viewer.role == UserRole.VENDOR.value and viewer.vendor_id != vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    return list(
        db.scalars(
            select(VendorVersion)
            .where(VendorVersion.vendor_id == vendor_id)
            .order_by(VendorVersion.version_number.desc())
        ).all()
    )


def get_document_for_download(db: Session, viewer: User, doc_id: int) -> tuple[VendorDocument, Path]:
    doc = db.get(VendorDocument, doc_id)
    if doc is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Document not found.")

    if viewer.role == UserRole.VENDOR.value and viewer.vendor_id != doc.vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Document not found.")

    file_path = Path(settings.UPLOAD_DIR) / doc.stored_filename
    if not file_path.is_file():
        raise AppError(status_code=404, code="NOT_FOUND", message="Document file not found.")

    db.add(
        AuditLog(
            actor_id=viewer.id,
            action="DOCUMENT_DOWNLOADED",
            entity_type="VENDOR_DOCUMENT",
            entity_id=str(doc.id),
            details={"vendor_id": doc.vendor_id, "document_type": doc.document_type},
        )
    )
    db.commit()
    return doc, file_path


def start_verification(db: Session, officer: User, vendor_id: int) -> VendorOut:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    if vendor.status == VendorStatus.UNDER_VERIFICATION.value:
        raise AppError(
            status_code=409,
            code="ALREADY_ASSIGNED",
            message="Vendor verification has already been started.",
        )

    target_status = VENDOR_TRANSITIONS.get((vendor.status, "start-verification"))
    if target_status is None:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot start verification from status {vendor.status}.",
        )

    from_status = vendor.status
    vendor.status = target_status
    vendor.verifier_id = officer.id

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="VERIFICATION_STARTED",
            entity_type="VENDOR",
            entity_id=str(vendor.id),
            details={"from_status": from_status, "to_status": target_status},
        )
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


def decide_document(
    db: Session,
    officer: User,
    vendor_id: int,
    doc_id: int,
    payload: DocumentDecisionRequest,
) -> VendorDocument:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    _require_assigned_verifier(vendor, officer)

    doc = db.scalar(
        select(VendorDocument).where(
            VendorDocument.id == doc_id,
            VendorDocument.vendor_id == vendor_id,
            VendorDocument.is_current == true(),
        )
    )
    if doc is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Current document not found.")

    if payload.decision == DocumentDecision.REJECTED and not payload.comment:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Rejection comment is required.",
            details=[{"field": "comment", "message": "Comment (10-500 chars) is required when rejecting."}],
        )

    doc.decision = payload.decision.value
    doc.decision_comment = payload.comment
    doc.decided_by = officer.id
    doc.decided_at = utc_now()

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="DOCUMENT_DECIDED",
            entity_type="VENDOR_DOCUMENT",
            entity_id=str(doc.id),
            details={
                "vendor_id": vendor.id,
                "document_type": doc.document_type,
                "decision": doc.decision,
            },
        )
    )
    db.commit()
    db.refresh(doc)
    return doc


def return_vendor(
    db: Session,
    officer: User,
    vendor_id: int,
    payload: VerificationCommentRequest,
) -> VendorOut:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    _require_assigned_verifier(vendor, officer)

    target_status = VENDOR_TRANSITIONS[(vendor.status, "return")]
    from_status = vendor.status
    vendor.status = target_status
    vendor.review_comment = payload.comment

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="VENDOR_RETURNED",
            entity_type="VENDOR",
            entity_id=str(vendor.id),
            details={"from_status": from_status, "to_status": target_status},
        )
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


def approve_vendor(
    db: Session,
    officer: User,
    vendor_id: int,
    payload: VerificationApproveRequest | None = None,
) -> VendorOut:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    _require_assigned_verifier(vendor, officer)

    current_docs = _current_documents(db, vendor.id)
    docs_by_type = {doc.document_type: doc for doc in current_docs}
    for doc_type in DocumentType:
        doc = docs_by_type.get(doc_type.value)
        if doc is None or doc.decision != DocumentDecision.VERIFIED.value:
            raise AppError(
                status_code=409,
                code="INVALID_TRANSITION",
                message="All 3 current documents must be VERIFIED before approving.",
            )

    target_status = VENDOR_TRANSITIONS[(vendor.status, "approve")]
    from_status = vendor.status
    vendor.status = target_status
    vendor.verified_at = utc_now()
    if payload and payload.comment:
        vendor.review_comment = payload.comment

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="VENDOR_APPROVED",
            entity_type="VENDOR",
            entity_id=str(vendor.id),
            details={"from_status": from_status, "to_status": target_status},
        )
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


def reject_vendor(
    db: Session,
    officer: User,
    vendor_id: int,
    payload: VerificationCommentRequest,
) -> VendorOut:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    _require_assigned_verifier(vendor, officer)

    target_status = VENDOR_TRANSITIONS[(vendor.status, "reject")]
    from_status = vendor.status
    vendor.status = target_status
    vendor.verified_at = utc_now()
    vendor.review_comment = payload.comment

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="VENDOR_REJECTED",
            entity_type="VENDOR",
            entity_id=str(vendor.id),
            details={"from_status": from_status, "to_status": target_status},
        )
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)
