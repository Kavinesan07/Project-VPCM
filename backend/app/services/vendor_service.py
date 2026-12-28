from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from app.core.encryption import decrypt_bank_account, encrypt_bank_account
from app.core.exceptions import AppError
from app.core.jurisdiction import mask_bank_account
from app.core.rbac import get_user_role_names, resolve_vendor_context
from app.dbmodel.base import utc_now
from app.dbmodel.enums import (
    DocumentDecision,
    DocumentType,
    UserRole,
    VendorMemberRole,
    VendorStatus,
)
from app.dbmodel.models import User, Vendor, VendorDocument, VendorVersion
from app.schemas.vendor import (
    DocumentDecisionRequest,
    VendorOut,
    VendorPatchRequest,
    VerificationApproveRequest,
    VerificationCommentRequest,
)
from app.services.audit_helper import write_audit
from app.services.notification_service import (
    get_active_user_ids_for_role,
    get_vendor_user_ids,
    notify_users,
)
from app.services.storage_service import (
    delete_document_best_effort,
    read_document_bytes,
    save_document,
    validate_upload_file,
)

# Explicit state machine (§6 + P2-4)
VENDOR_TRANSITIONS: dict[tuple[str, str], str] = {
    (VendorStatus.DRAFT.value, "submit"): VendorStatus.SUBMITTED.value,
    (VendorStatus.NEEDS_CORRECTION.value, "submit"): VendorStatus.UNDER_VERIFICATION.value,
    (VendorStatus.SUBMITTED.value, "start-verification"): VendorStatus.UNDER_VERIFICATION.value,
    (VendorStatus.UNDER_VERIFICATION.value, "return"): VendorStatus.NEEDS_CORRECTION.value,
    (VendorStatus.UNDER_VERIFICATION.value, "approve"): VendorStatus.APPROVED.value,
    (VendorStatus.UNDER_VERIFICATION.value, "recommend"): VendorStatus.PENDING_COMPLIANCE_DECISION.value,
    (VendorStatus.UNDER_VERIFICATION.value, "reject"): VendorStatus.REJECTED.value,
}

EDITABLE_VENDOR_STATUSES = {
    VendorStatus.DRAFT.value,
    VendorStatus.NEEDS_CORRECTION.value,
}

RENEWAL_UPLOAD_STATUSES = {
    VendorStatus.ACTIVE.value,
    VendorStatus.APPROVED.value,
    VendorStatus.RESTRICTED.value,
}

ELIGIBLE_VENDOR_STATUSES = {
    VendorStatus.ACTIVE.value,
    VendorStatus.APPROVED.value,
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


# ----------------------------------------- Internal helper (_masked_bank_for_vendor) | Used by: _build_snapshot, _to_vendor_out
def _masked_bank_for_vendor(vendor: Vendor) -> str | None:
    if vendor.bank_account_last4:
        return f"****{vendor.bank_account_last4}"
    plain = decrypt_bank_account(vendor.bank_account_number)
    return mask_bank_account(plain)


# --------------------------------------------------------------------- Service helper | Used by: services/compliance_service.py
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
        "bank_account_number": _masked_bank_for_vendor(vendor),
        "declaration_accepted": vendor.declaration_accepted,
        "declaration_version": vendor.declaration_version,
        "status": vendor.status,
    }


# --------------------------------------------------------------------- Service helper | Used by: services/compliance_service.py
def _current_documents(db: Session, vendor_id: int) -> list[VendorDocument]:
    return list(
        db.scalars(
            select(VendorDocument)
            .where(VendorDocument.vendor_id == vendor_id, VendorDocument.is_current == true())
            .order_by(VendorDocument.document_type.asc())
        ).all()
    )


# --------------------------------------------------------------------- Service helper | Used by: services/compliance_service.py
def _to_vendor_out(db: Session, vendor: Vendor) -> VendorOut:
    docs = _current_documents(db, vendor.id)
    data = {col: getattr(vendor, col) for col in VendorOut.model_fields if col != "documents"}
    data["bank_account_number"] = _masked_bank_for_vendor(vendor)
    data["documents"] = docs
    return VendorOut.model_validate(data)


# --------------------------------------------------------------------- Service helper | Used by: services/compliance_service.py
def _get_own_vendor(db: Session, user: User, *, require_owner: bool = False) -> Vendor:
    vendor_id, member_role = resolve_vendor_context(db, user)
    if not vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor profile not found.")
    if require_owner and member_role != VendorMemberRole.OWNER.value:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only a vendor OWNER can perform this action.",
        )
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor profile not found.")
    return vendor


# --------------------------------------------------------------------- Service helper | Used by: services/compliance_service.py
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


# ------------------------------------------------------------------- Used by routes: GET /api/v1/vendors/me (vendors.py) [READ]
def get_own_vendor_profile(db: Session, user: User) -> VendorOut:
    vendor = _get_own_vendor(db, user)
    return _to_vendor_out(db, vendor)


# --------------------------------------------------------------- Used by routes: PATCH /api/v1/vendors/me (vendors.py) [UPDATE]
def update_own_vendor_profile(db: Session, user: User, payload: VendorPatchRequest) -> VendorOut:
    vendor_id, member_role = resolve_vendor_context(db, user)
    if not vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor profile not found.")
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor profile not found.")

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

    fields_to_update = payload.model_fields_set - {"version", "change_reason"}
    if member_role == VendorMemberRole.STAFF.value and (
        fields_to_update & {"bank_name", "bank_account_number", "declaration_accepted"}
    ):
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Vendor STAFF members cannot update bank details or accept the declaration.",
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

    old_snapshot = _build_snapshot(vendor)
    changed_fields: list[str] = []
    for field in fields_to_update:
        value = getattr(payload, field)
        if field == "organization_type" and value is not None:
            value = value.value
        if field == "bank_account_number":
            if value:
                vendor.bank_account_last4 = value[-4:]
                value = encrypt_bank_account(value)
            else:
                vendor.bank_account_last4 = None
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
    new_snapshot = _build_snapshot(vendor)
    field_diffs = {
        k: {"old": old_snapshot.get(k), "new": new_snapshot.get(k)}
        for k in old_snapshot
        if old_snapshot.get(k) != new_snapshot.get(k)
    }

    db.add(
        VendorVersion(
            vendor_id=vendor.id,
            version_number=vendor.version,
            snapshot=new_snapshot,
            change_reason=payload.change_reason,
            changed_by=user.id,
        )
    )
    write_audit(
        db,
        actor_id=user.id,
        action="VENDOR_UPDATED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={"version": vendor.version, "fields": sorted(changed_fields), "changes": field_diffs},
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


# ------------------------------------------------------ Used by routes: POST /api/v1/vendors/me/documents (vendors.py) [CREATE]
def upload_vendor_document(
    db: Session,
    user: User,
    document_type: DocumentType,
    original_filename: str,
    content: bytes,
    expires_on: date | None = None,
) -> VendorDocument:
    vendor = _get_own_vendor(db, user)

    allowed_statuses = EDITABLE_VENDOR_STATUSES | RENEWAL_UPLOAD_STATUSES
    if vendor.status not in allowed_statuses:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Documents cannot be uploaded while vendor is in status {vendor.status}.",
        )

    is_change_request_proof = (
        vendor.status in RENEWAL_UPLOAD_STATUSES and document_type == DocumentType.BANK_PROOF
    )
    if vendor.status in RENEWAL_UPLOAD_STATUSES and document_type not in (
        DocumentType.REGISTRATION_CERTIFICATE,
        DocumentType.TAX_CERTIFICATE,
        DocumentType.BANK_PROOF,
    ):
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Unsupported document update for vendor in active compliance state.",
        )

    ext, content_type = validate_upload_file(original_filename, content)
    stored_ref = save_document(ext, content, subfolder="vendors")

    try:
        if not is_change_request_proof:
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
            stored_filename=stored_ref,
            content_type=content_type,
            file_size=len(content),
            is_current=not is_change_request_proof,
            expires_on=expires_on,
            decision=None,
            decision_comment=None,
            decided_by=None,
            decided_at=None,
            uploaded_by=user.id,
        )
        db.add(doc)
        db.flush()

        write_audit(
            db,
            actor_id=user.id,
            action="DOCUMENT_UPLOADED",
            entity_type="VENDOR_DOCUMENT",
            entity_id=doc.id,
            details={
                "vendor_id": vendor.id,
                "document_type": doc.document_type,
                "expires_on": expires_on.isoformat() if expires_on else None,
            },
        )
        if vendor.status in RENEWAL_UPLOAD_STATUSES:
            notify_users(
                db,
                user_ids=get_active_user_ids_for_role(db, UserRole.VERIFICATION_OFFICER.value),
                event_type="RENEWAL_UPLOADED",
                title="Vendor Renewal Document Uploaded",
                message=f"{vendor.legal_name} uploaded a new {doc.document_type} for renewal review.",
                entity_type="VENDOR_DOCUMENT",
                entity_id=doc.id,
            )
        db.commit()
        db.refresh(doc)
        return doc
    except Exception:
        db.rollback()
        delete_document_best_effort(stored_ref)
        raise


# --------------------------------------------------------- Used by routes: POST /api/v1/vendors/me/submit (vendors.py) [ACTION]
def submit_own_vendor_profile(db: Session, user: User) -> VendorOut:
    if not user.email_verified:
        raise AppError(
            status_code=403,
            code="EMAIL_NOT_VERIFIED",
            message="Verify your email address before submitting your vendor profile.",
        )

    vendor = _get_own_vendor(db, user, require_owner=True)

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

    write_audit(
        db,
        actor_id=user.id,
        action="VENDOR_SUBMITTED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={"from_status": from_status, "to_status": target_status},
    )
    notify_users(
        db,
        user_ids=get_active_user_ids_for_role(db, UserRole.VERIFICATION_OFFICER.value),
        event_type="VENDOR_SUBMITTED",
        title="Vendor Profile Submitted",
        message=f"{vendor.legal_name} submitted their profile for KYC verification.",
        entity_type="VENDOR",
        entity_id=vendor.id,
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


# ---------------------------------------------------------------------- Used by routes: GET /api/v1/vendors (vendors.py) [READ]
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

    viewer_roles = get_user_role_names(db, viewer)
    privileged_roles = {
        UserRole.VERIFICATION_OFFICER.value,
        UserRole.COMPLIANCE_MANAGER.value,
        UserRole.AUDITOR.value,
        UserRole.ADMIN.value,
    }
    if UserRole.PROCUREMENT_OFFICER.value in viewer_roles and not (viewer_roles & privileged_roles):
        stmt = stmt.where(Vendor.status.in_(ELIGIBLE_VENDOR_STATUSES))
        count_stmt = count_stmt.where(Vendor.status.in_(ELIGIBLE_VENDOR_STATUSES))
        if status is not None and status.value not in ELIGIBLE_VENDOR_STATUSES:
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


# ------------------------ Used by routes: GET /api/v2/vendors/{vendor_id} (v2_vendors.py) [READ]; GET /api/v1/vendors/{vendor_id} (vendors.py) [READ]
def get_vendor_detail(db: Session, viewer: User, vendor_id: int) -> VendorOut:
    viewer_roles = get_user_role_names(db, viewer)
    if viewer_roles == {UserRole.VENDOR.value}:
        own_vid, _ = resolve_vendor_context(db, viewer)
        if own_vid != vendor_id:
            raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    privileged = {
        UserRole.VENDOR.value,
        UserRole.VERIFICATION_OFFICER.value,
        UserRole.COMPLIANCE_MANAGER.value,
        UserRole.AUDITOR.value,
        UserRole.ADMIN.value,
    }
    if (
        UserRole.PROCUREMENT_OFFICER.value in viewer_roles
        and not (viewer_roles & privileged)
        and vendor.status not in ELIGIBLE_VENDOR_STATUSES
    ):
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    return _to_vendor_out(db, vendor)


# ------------------------------------------------- Used by routes: GET /api/v1/vendors/{vendor_id}/versions (vendors.py) [READ]
def list_vendor_versions(db: Session, viewer: User, vendor_id: int) -> list[VendorVersion]:
    viewer_roles = get_user_role_names(db, viewer)
    if viewer_roles == {UserRole.VENDOR.value}:
        own_vid, _ = resolve_vendor_context(db, viewer)
        if own_vid != vendor_id:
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


# -------------------------------------------------- Used by routes: GET /api/v1/documents/{doc_id}/download (vendors.py) [READ]
def get_document_for_download(db: Session, viewer: User, doc_id: int) -> tuple[VendorDocument, bytes]:
    doc = db.get(VendorDocument, doc_id)
    if doc is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Document not found.")

    viewer_roles = get_user_role_names(db, viewer)
    if viewer_roles == {UserRole.VENDOR.value}:
        own_vid, _ = resolve_vendor_context(db, viewer)
        if own_vid != doc.vendor_id:
            raise AppError(status_code=404, code="NOT_FOUND", message="Document not found.")

    content = read_document_bytes(doc.stored_filename)

    write_audit(
        db,
        actor_id=viewer.id,
        action="DOCUMENT_DOWNLOADED",
        entity_type="VENDOR_DOCUMENT",
        entity_id=doc.id,
        details={"vendor_id": doc.vendor_id, "document_type": doc.document_type},
    )
    db.commit()
    return doc, content


# ------------------------------------ Used by routes: POST /api/v1/vendors/{vendor_id}/start-verification (vendors.py) [ACTION]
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

    write_audit(
        db,
        actor_id=officer.id,
        action="VERIFICATION_STARTED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={"from_status": from_status, "to_status": target_status},
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


# --------------------------- Used by routes: POST /api/v1/vendors/{vendor_id}/documents/{doc_id}/decision (vendors.py) [ACTION]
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

    if vendor.status in RENEWAL_UPLOAD_STATUSES:
        # Renewal document review for an active or restricted vendor (P2-6)
        from app.services.compliance_service import review_renewal_document

        return review_renewal_document(db, officer, vendor, doc_id, payload)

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
    if payload.expires_on is not None:
        doc.expires_on = payload.expires_on

    write_audit(
        db,
        actor_id=officer.id,
        action="DOCUMENT_DECIDED",
        entity_type="VENDOR_DOCUMENT",
        entity_id=doc.id,
        details={
            "vendor_id": vendor.id,
            "document_type": doc.document_type,
            "decision": doc.decision,
        },
    )
    db.commit()
    db.refresh(doc)
    return doc


# ------------------------------------------------ Used by routes: POST /api/v1/vendors/{vendor_id}/return (vendors.py) [ACTION]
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

    write_audit(
        db,
        actor_id=officer.id,
        action="VENDOR_RETURNED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={"from_status": from_status, "to_status": target_status},
    )
    notify_users(
        db,
        user_ids=get_vendor_user_ids(db, vendor.id, owners_only=True),
        event_type="VENDOR_RETURNED",
        title="Vendor Profile Returned",
        message=f"Verification returned your profile for corrections: {payload.comment}",
        entity_type="VENDOR",
        entity_id=vendor.id,
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


# ----------------------------------------------- Used by routes: POST /api/v1/vendors/{vendor_id}/approve (vendors.py) [ACTION]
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

    write_audit(
        db,
        actor_id=officer.id,
        action="VENDOR_APPROVED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={"from_status": from_status, "to_status": target_status},
    )
    notify_users(
        db,
        user_ids=get_vendor_user_ids(db, vendor.id, owners_only=True),
        event_type="VENDOR_APPROVED",
        title="Vendor Profile Approved",
        message=f"{vendor.legal_name} has been approved.",
        entity_type="VENDOR",
        entity_id=vendor.id,
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


# ------------------------------------------------ Used by routes: POST /api/v1/vendors/{vendor_id}/reject (vendors.py) [ACTION]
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

    write_audit(
        db,
        actor_id=officer.id,
        action="VENDOR_REJECTED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={"from_status": from_status, "to_status": target_status},
    )
    notify_users(
        db,
        user_ids=get_vendor_user_ids(db, vendor.id, owners_only=True),
        event_type="VENDOR_REJECTED",
        title="Vendor Profile Rejected",
        message=f"Your vendor verification was rejected: {payload.comment}",
        entity_type="VENDOR",
        entity_id=vendor.id,
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)
