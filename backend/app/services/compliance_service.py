import hashlib
import logging
import secrets
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from app.core.encryption import decrypt_bank_account, encrypt_bank_account
from app.core.exceptions import AppError
from app.core.permissions import raise_sod_error
from app.core.rbac import resolve_vendor_context
from app.dbmodel.base import utc_now
from app.dbmodel.enums import (
    ChangeRequestStatus,
    ChangeRequestType,
    ComplianceFinalDecision,
    ComplianceRecommendationDecision,
    DocumentDecision,
    DocumentType,
    QuotationStatus,
    RequirementStatus,
    UserRole,
    VendorMemberRole,
    VendorStatus,
)
from app.dbmodel.models import (
    Invitation,
    Quotation,
    Requirement,
    User,
    Vendor,
    VendorChangeRequest,
    VendorDocument,
    VendorMember,
    VendorMemberInvite,
    VendorVersion,
)
from app.schemas.vendor import (
    ComplianceFinalDecisionRequest,
    ComplianceRecommendRequest,
    DocumentDecisionRequest,
    UnmaskedBankDetailsOut,
    VendorChangeDecisionRequest,
    VendorChangeRequestCreate,
    VendorChangeRequestOut,
    VendorMemberInviteOut,
    VendorMemberInviteRequest,
    VendorMemberOut,
    VendorOut,
    VendorStatusReasonRequest,
    VersionCompareOut,
    VersionDiffItemOut,
)
from app.services.audit_helper import write_audit
from app.services.notification_service import (
    get_active_user_ids_for_role,
    get_vendor_user_ids,
    notify_users,
)
from app.services.vendor_service import (
    _build_snapshot,
    _current_documents,
    _get_own_vendor,
    _require_assigned_verifier,
    _to_vendor_out,
)

logger = logging.getLogger("vpcm.compliance")


# --------------------------------------------- Used by routes: POST /api/v1/vendors/{vendor_id}/recommend (vendors.py) [ACTION]
def recommend_vendor_decision(
    db: Session,
    officer: User,
    vendor_id: int,
    payload: ComplianceRecommendRequest,
) -> VendorOut:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    _require_assigned_verifier(vendor, officer)

    if payload.decision == ComplianceRecommendationDecision.APPROVE:
        docs_by_type = {doc.document_type: doc for doc in _current_documents(db, vendor.id)}
        for doc_type in DocumentType:
            doc = docs_by_type.get(doc_type.value)
            if doc is None or doc.decision != DocumentDecision.VERIFIED.value:
                raise AppError(
                    status_code=409,
                    code="INVALID_TRANSITION",
                    message="All 3 current documents must be VERIFIED before recommending approval.",
                )

    from_status = vendor.status
    vendor.status = VendorStatus.PENDING_COMPLIANCE_DECISION.value
    vendor.compliance_recommendation = payload.decision.value
    vendor.compliance_recommended_by = officer.id
    vendor.compliance_recommended_at = utc_now()
    vendor.review_comment = payload.comment

    write_audit(
        db,
        actor_id=officer.id,
        action="VENDOR_RECOMMENDED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={
            "from_status": from_status,
            "to_status": vendor.status,
            "recommendation": payload.decision.value,
        },
    )
    notify_users(
        db,
        user_ids=get_active_user_ids_for_role(db, UserRole.COMPLIANCE_MANAGER.value),
        event_type="COMPLIANCE_RECOMMENDATION_READY",
        title="Compliance Decision Required",
        message=f"{vendor.legal_name} is ready for final compliance decision ({payload.decision.value}).",
        entity_type="VENDOR",
        entity_id=vendor.id,
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


# ---------------------------------------- Used by routes: POST /api/v1/vendors/{vendor_id}/final-decision (vendors.py) [ACTION]
def final_decide_vendor(
    db: Session,
    manager: User,
    vendor_id: int,
    payload: ComplianceFinalDecisionRequest,
) -> VendorOut:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    if vendor.status != VendorStatus.PENDING_COMPLIANCE_DECISION.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Final decision is not allowed from status {vendor.status}.",
        )

    if vendor.verifier_id == manager.id or vendor.compliance_recommended_by == manager.id:
        raise_sod_error(
            "A vendor's verification officer cannot make the Compliance Manager final decision."
        )

    is_override = (
        (
            vendor.compliance_recommendation == ComplianceRecommendationDecision.APPROVE.value
            and payload.decision == ComplianceFinalDecision.REJECT
        )
        or (
            vendor.compliance_recommendation == ComplianceRecommendationDecision.REJECT.value
            and payload.decision == ComplianceFinalDecision.APPROVE
        )
    )
    if is_override and len(payload.comment) < 50:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Override requires a detailed justification.",
            details=[
                {
                    "field": "comment",
                    "message": "Overriding the verifier recommendation requires at least 50 characters.",
                }
            ],
        )

    from_status = vendor.status
    now = utc_now()
    if payload.decision == ComplianceFinalDecision.APPROVE:
        vendor.status = VendorStatus.ACTIVE.value
        vendor.verified_at = now
        audit_action = "VENDOR_APPROVED"
    elif payload.decision == ComplianceFinalDecision.REJECT:
        vendor.status = VendorStatus.REJECTED.value
        vendor.verified_at = now
        audit_action = "VENDOR_REJECTED"
    else:
        vendor.status = VendorStatus.UNDER_VERIFICATION.value
        audit_action = "VENDOR_RETURNED_TO_VERIFIER"

    vendor.compliance_manager_id = manager.id
    vendor.compliance_comment = payload.comment
    vendor.compliance_decided_at = now

    write_audit(
        db,
        actor_id=manager.id,
        action=audit_action,
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={
            "from_status": from_status,
            "to_status": vendor.status,
            "override": is_override,
        },
    )
    if payload.decision in (
        ComplianceFinalDecision.APPROVE,
        ComplianceFinalDecision.REJECT,
    ):
        notify_users(
            db,
            user_ids=get_vendor_user_ids(db, vendor.id, owners_only=True),
            event_type=audit_action,
            title=f"Vendor {vendor.status.title()}",
            message=f"Compliance decision recorded for {vendor.legal_name}: {vendor.status}.",
            entity_type="VENDOR",
            entity_id=vendor.id,
        )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


# ------------------------------------------------------------------------- Service helper | Used by: services/vendor_service.py
def review_renewal_document(
    db: Session,
    officer: User,
    vendor: Vendor,
    doc_id: int,
    payload: DocumentDecisionRequest,
) -> VendorDocument:
    doc = db.scalar(
        select(VendorDocument).where(
            VendorDocument.id == doc_id,
            VendorDocument.vendor_id == vendor.id,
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
            "renewal": True,
        },
    )

    if vendor.status == VendorStatus.RESTRICTED.value and _all_mandatory_docs_valid(db, vendor.id):
        vendor.status = VendorStatus.ACTIVE.value
        vendor.status_changed_at = utc_now()
        write_audit(
            db,
            actor_id=officer.id,
            action="VENDOR_REINSTATED",
            entity_type="VENDOR",
            entity_id=vendor.id,
            details={"from_status": VendorStatus.RESTRICTED.value, "to_status": VendorStatus.ACTIVE.value},
        )
        notify_users(
            db,
            user_ids=get_vendor_user_ids(db, vendor.id, owners_only=True),
            event_type="VENDOR_REINSTATED",
            title="Vendor Reinstated",
            message="All mandatory documents are verified and current. Your account is ACTIVE.",
            entity_type="VENDOR",
            entity_id=vendor.id,
        )

    db.commit()
    db.refresh(doc)
    return doc


# ----------------------------- Internal helper (_all_mandatory_docs_valid) | Used by: reinstate_vendor, review_renewal_document
def _all_mandatory_docs_valid(db: Session, vendor_id: int, today: date | None = None) -> bool:
    check_date = today or utc_now().date()
    docs_by_type = {d.document_type: d for d in _current_documents(db, vendor_id)}
    for dt in DocumentType:
        d = docs_by_type.get(dt.value)
        if d is None or d.decision != DocumentDecision.VERIFIED.value:
            return False
        if d.expires_on is not None and d.expires_on <= check_date:
            return False
    return True


# ----------------------------------------------- Used by routes: POST /api/v1/vendors/{vendor_id}/suspend (vendors.py) [ACTION]
def suspend_vendor(
    db: Session,
    manager: User,
    vendor_id: int,
    payload: VendorStatusReasonRequest,
) -> VendorOut:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    if vendor.status not in {
        VendorStatus.ACTIVE.value,
        VendorStatus.APPROVED.value,
        VendorStatus.RESTRICTED.value,
    }:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot suspend vendor from status {vendor.status}.",
        )

    from_status = vendor.status
    vendor.status = VendorStatus.SUSPENDED.value
    vendor.status_reason = payload.reason
    vendor.status_changed_at = utc_now()

    # Withdraw open invitations on DRAFT/PUBLISHED requirements
    open_invs = list(
        db.scalars(
            select(Invitation)
            .join(Requirement, Requirement.id == Invitation.requirement_id)
            .where(
                Invitation.vendor_id == vendor.id,
                Requirement.status.in_(
                    [RequirementStatus.DRAFT.value, RequirementStatus.PUBLISHED.value]
                ),
            )
        ).all()
    )
    for inv in open_invs:
        inv.is_withdrawn = True

    write_audit(
        db,
        actor_id=manager.id,
        action="VENDOR_SUSPENDED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={"from_status": from_status, "to_status": vendor.status, "reason": payload.reason},
    )
    notify_users(
        db,
        user_ids=get_vendor_user_ids(db, vendor.id, owners_only=True),
        event_type="VENDOR_SUSPENDED",
        title="Vendor Suspended",
        message=f"Your vendor account was suspended: {payload.reason}",
        entity_type="VENDOR",
        entity_id=vendor.id,
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


# --------------------------------------------- Used by routes: POST /api/v1/vendors/{vendor_id}/reinstate (vendors.py) [ACTION]
def reinstate_vendor(
    db: Session,
    manager: User,
    vendor_id: int,
    payload: VendorStatusReasonRequest,
) -> VendorOut:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    if vendor.status not in {
        VendorStatus.SUSPENDED.value,
        VendorStatus.RESTRICTED.value,
        VendorStatus.APPROVED.value,
    }:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot activate or reinstate vendor from status {vendor.status}.",
        )

    if not _all_mandatory_docs_valid(db, vendor.id):
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="All mandatory documents must be VERIFIED and unexpired before reinstatement.",
        )

    from_status = vendor.status
    vendor.status = VendorStatus.ACTIVE.value
    vendor.status_reason = payload.reason
    vendor.status_changed_at = utc_now()

    write_audit(
        db,
        actor_id=manager.id,
        action="VENDOR_REINSTATED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={"from_status": from_status, "to_status": VendorStatus.ACTIVE.value, "reason": payload.reason},
    )
    notify_users(
        db,
        user_ids=get_vendor_user_ids(db, vendor.id, owners_only=True),
        event_type="VENDOR_REINSTATED",
        title="Vendor Reinstated",
        message=f"Your vendor account is ACTIVE again: {payload.reason}",
        entity_type="VENDOR",
        entity_id=vendor.id,
    )
    db.commit()
    db.refresh(vendor)
    return _to_vendor_out(db, vendor)


# ----------------------------------------------------------- Used by routes: GET /api/v1/vendors/me/members (vendors.py) [READ]
def list_vendor_members(db: Session, user: User) -> list[VendorMemberOut]:
    vendor = _get_own_vendor(db, user)
    rows = db.execute(
        select(VendorMember, User)
        .join(User, User.id == VendorMember.user_id)
        .where(VendorMember.vendor_id == vendor.id, VendorMember.is_active == true())
        .order_by(VendorMember.id.asc())
    ).all()
    return [
        VendorMemberOut(
            id=m.id,
            vendor_id=m.vendor_id,
            user_id=m.user_id,
            email=u.email,
            full_name=u.full_name,
            member_role=m.member_role,
            is_active=m.is_active,
            created_at=m.created_at,
        )
        for m, u in rows
    ]


# -------------------------------------------------------- Used by routes: POST /api/v1/vendors/me/members (vendors.py) [CREATE]
def invite_vendor_member(
    db: Session, owner: User, payload: VendorMemberInviteRequest
) -> VendorMemberInviteOut:
    vendor = _get_own_vendor(db, owner, require_owner=True)

    existing_user = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    if existing_user is not None:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Email is already registered.",
            details=[{"field": "email", "message": "Email already belongs to an existing user."}],
        )

    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = utc_now() + timedelta(hours=72)

    invite = VendorMemberInvite(
        vendor_id=vendor.id,
        email=payload.email,
        member_role=payload.member_role.value,
        token_hash=token_hash,
        invited_by=owner.id,
        expires_at=expires_at,
    )
    db.add(invite)
    db.flush()

    write_audit(
        db,
        actor_id=owner.id,
        action="VENDOR_MEMBER_INVITED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={"email": payload.email, "member_role": payload.member_role.value},
    )
    db.commit()
    db.refresh(invite)

    logger.info(
        "Vendor member invite for %s (vendor_id=%s): /accept-invite?token=%s",
        payload.email,
        vendor.id,
        raw_token,
    )
    return VendorMemberInviteOut(
        id=invite.id,
        vendor_id=vendor.id,
        email=invite.email,
        member_role=invite.member_role,
        invite_token=raw_token,
        expires_at=invite.expires_at,
    )


# ------------------------------------------ Used by routes: DELETE /api/v1/vendors/me/members/{member_id} (vendors.py) [DELETE]
def remove_vendor_member(db: Session, owner: User, member_id: int) -> None:
    vendor = _get_own_vendor(db, owner, require_owner=True)
    member = db.scalar(
        select(VendorMember).where(
            VendorMember.id == member_id,
            VendorMember.vendor_id == vendor.id,
            VendorMember.is_active == true(),
        )
    )
    if member is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor member not found.")

    if member.member_role == VendorMemberRole.OWNER.value:
        owner_count = (
            db.scalar(
                select(func.count())
                .select_from(VendorMember)
                .where(
                    VendorMember.vendor_id == vendor.id,
                    VendorMember.member_role == VendorMemberRole.OWNER.value,
                    VendorMember.is_active == true(),
                )
            )
            or 0
        )
        if owner_count <= 1:
            raise AppError(
                status_code=409,
                code="INVALID_TRANSITION",
                message="Cannot remove the last OWNER of a vendor.",
            )

    member.is_active = False
    target_user = db.get(User, member.user_id)
    if target_user is not None:
        target_user.is_active = False

    write_audit(
        db,
        actor_id=owner.id,
        action="VENDOR_MEMBER_REMOVED",
        entity_type="VENDOR_MEMBER",
        entity_id=member.id,
        details={"vendor_id": vendor.id, "removed_user_id": member.user_id},
    )
    db.commit()


# ------------------------------------------------ Used by routes: POST /api/v1/vendors/me/change-requests (vendors.py) [CREATE]
def create_change_request(
    db: Session, user: User, payload: VendorChangeRequestCreate
) -> VendorChangeRequestOut:
    vendor_id, member_role = resolve_vendor_context(db, user)
    if not vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor profile not found.")
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor profile not found.")

    if vendor.status not in {VendorStatus.ACTIVE.value, VendorStatus.APPROVED.value}:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Only ACTIVE vendors can submit profile or bank change requests.",
        )

    changes: dict[str, Any] = {}
    if payload.change_type == ChangeRequestType.PROFILE:
        for field in ("contact_name", "business_email", "phone", "address_line", "city"):
            val = getattr(payload, field)
            if val is not None:
                changes[field] = val
        if not changes:
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Provide at least one profile field to update.",
            )
    else:
        if member_role != VendorMemberRole.OWNER.value:
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="Only a vendor OWNER can request bank account changes.",
            )
        if not payload.bank_name or not payload.bank_account_number or not payload.bank_proof_document_id:
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Bank change requires bank_name, bank_account_number, and bank_proof_document_id.",
            )
        doc = db.scalar(
            select(VendorDocument).where(
                VendorDocument.id == payload.bank_proof_document_id,
                VendorDocument.vendor_id == vendor.id,
                VendorDocument.document_type == DocumentType.BANK_PROOF.value,
            )
        )
        if doc is None:
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Referenced BANK_PROOF document not found for this vendor.",
            )
        changes = {
            "bank_name": payload.bank_name,
            "bank_account_number": encrypt_bank_account(payload.bank_account_number),
            "bank_account_last4": payload.bank_account_number[-4:],
            "bank_account_masked": f"****{payload.bank_account_number[-4:]}",
        }

    req = VendorChangeRequest(
        vendor_id=vendor.id,
        requested_by=user.id,
        change_type=payload.change_type.value,
        payload=changes,
        previous_snapshot=_build_snapshot(vendor),
        status=ChangeRequestStatus.PENDING_VERIFICATION.value,
        bank_proof_document_id=payload.bank_proof_document_id,
    )
    db.add(req)
    db.flush()

    write_audit(
        db,
        actor_id=user.id,
        action="CHANGE_REQUEST_CREATED",
        entity_type="VENDOR_CHANGE_REQUEST",
        entity_id=req.id,
        details={"vendor_id": vendor.id, "change_type": req.change_type},
    )
    notify_users(
        db,
        user_ids=get_active_user_ids_for_role(db, UserRole.VERIFICATION_OFFICER.value),
        event_type="VENDOR_CHANGE_REQUEST_SUBMITTED",
        title="Vendor Change Request Submitted",
        message=f"{vendor.legal_name} submitted a {req.change_type} change request (#{req.id}).",
        entity_type="VENDOR_CHANGE_REQUEST",
        entity_id=req.id,
    )
    db.commit()
    db.refresh(req)
    return _sanitize_change_request_for_out(req)


# ------------------------ Internal helper (_sanitize_change_request_for_out) | Used by: create_change_request, decide_change_request, list_change_requests
def _sanitize_change_request_for_out(req: VendorChangeRequest) -> VendorChangeRequestOut:
    out = VendorChangeRequestOut.model_validate(req)
    if req.change_type == ChangeRequestType.BANK.value:
        masked_payload = dict(req.payload)
        masked_payload.pop("bank_account_number", None)
        masked_payload.pop("bank_account_last4", None)
        out = out.model_copy(update={"payload": masked_payload})
    return out


# ------------------------------------------------------ Used by routes: GET /api/v1/vendors/change-requests (vendors.py) [READ]
def list_change_requests(db: Session, user: User) -> list[VendorChangeRequestOut]:
    stmt = select(VendorChangeRequest).order_by(VendorChangeRequest.id.desc())
    if user.role == UserRole.VENDOR.value:
        vendor = _get_own_vendor(db, user)
        stmt = stmt.where(VendorChangeRequest.vendor_id == vendor.id)
    rows = list(db.scalars(stmt).all())
    return [_sanitize_change_request_for_out(r) for r in rows]


# ------------------------------ Internal helper (_apply_change_request) | Used by: decide_change_request, verify_change_request
def _apply_change_request(db: Session, req: VendorChangeRequest, actor_id: int) -> None:
    vendor = db.get(Vendor, req.vendor_id)
    assert vendor is not None
    old_snapshot = _build_snapshot(vendor)

    if req.change_type == ChangeRequestType.PROFILE.value:
        for k, v in req.payload.items():
            setattr(vendor, k, v)
    else:
        vendor.bank_name = req.payload["bank_name"]
        vendor.bank_account_number = req.payload["bank_account_number"]
        vendor.bank_account_last4 = req.payload["bank_account_last4"]

    vendor.version += 1
    new_snapshot = _build_snapshot(vendor)
    db.add(
        VendorVersion(
            vendor_id=vendor.id,
            version_number=vendor.version,
            snapshot=new_snapshot,
            change_reason=f"Applied {req.change_type} change request #{req.id}",
            changed_by=actor_id,
        )
    )
    diffs = {
        k: {"old": old_snapshot.get(k), "new": new_snapshot.get(k)}
        for k in old_snapshot
        if old_snapshot.get(k) != new_snapshot.get(k)
    }
    write_audit(
        db,
        actor_id=actor_id,
        action="VENDOR_UPDATED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={"change_request_id": req.id, "changes": diffs},
    )


# ------------------------------- Used by routes: POST /api/v1/vendors/change-requests/{request_id}/verify (vendors.py) [ACTION]
def verify_change_request(
    db: Session,
    officer: User,
    request_id: int,
    payload: VendorChangeDecisionRequest,
) -> VendorChangeRequestOut:
    req = db.get(VendorChangeRequest, request_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Change request not found.")

    if req.status != ChangeRequestStatus.PENDING_VERIFICATION.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Change request cannot be verified from status {req.status}.",
        )

    now = utc_now()
    req.verifier_id = officer.id
    req.verifier_comment = payload.comment
    req.verified_at = now

    if not payload.approve:
        req.status = ChangeRequestStatus.REJECTED.value
        req.decided_at = now
    elif req.change_type == ChangeRequestType.PROFILE.value:
        req.status = ChangeRequestStatus.APPROVED.value
        req.decided_at = now
        _apply_change_request(db, req, officer.id)
    else:
        req.status = ChangeRequestStatus.PENDING_COMPLIANCE.value

    write_audit(
        db,
        actor_id=officer.id,
        action="CHANGE_REQUEST_VERIFIED",
        entity_type="VENDOR_CHANGE_REQUEST",
        entity_id=req.id,
        details={"approve": payload.approve, "status": req.status},
    )
    if req.status == ChangeRequestStatus.PENDING_COMPLIANCE.value:
        notify_users(
            db,
            user_ids=get_active_user_ids_for_role(db, UserRole.COMPLIANCE_MANAGER.value),
            event_type="VENDOR_CHANGE_REQUEST_READY",
            title="Bank Change Request Needs Approval",
            message=f"Verified bank change request #{req.id} awaits final Compliance decision.",
            entity_type="VENDOR_CHANGE_REQUEST",
            entity_id=req.id,
        )
    else:
        notify_users(
            db,
            user_ids=get_vendor_user_ids(db, req.vendor_id, owners_only=True),
            event_type="VENDOR_CHANGE_REQUEST_DECIDED",
            title=f"Change Request {req.status.title()}",
            message=f"Your {req.change_type} change request #{req.id} was {req.status.lower()}.",
            entity_type="VENDOR_CHANGE_REQUEST",
            entity_id=req.id,
        )
    db.commit()
    db.refresh(req)
    return _sanitize_change_request_for_out(req)


# ------------------------------- Used by routes: POST /api/v1/vendors/change-requests/{request_id}/decide (vendors.py) [ACTION]
def decide_change_request(
    db: Session,
    manager: User,
    request_id: int,
    payload: VendorChangeDecisionRequest,
) -> VendorChangeRequestOut:
    req = db.get(VendorChangeRequest, request_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Change request not found.")

    if req.status != ChangeRequestStatus.PENDING_COMPLIANCE.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Change request cannot be decided from status {req.status}.",
        )

    if req.verifier_id == manager.id:
        raise_sod_error(
            "Verification officer cannot act as Compliance Manager on the same bank change request."
        )

    now = utc_now()
    req.compliance_manager_id = manager.id
    req.compliance_comment = payload.comment
    req.decided_at = now

    if payload.approve:
        req.status = ChangeRequestStatus.APPROVED.value
        _apply_change_request(db, req, manager.id)
    else:
        req.status = ChangeRequestStatus.REJECTED.value

    notify_users(
        db,
        user_ids=get_vendor_user_ids(db, req.vendor_id, owners_only=True),
        event_type="VENDOR_CHANGE_REQUEST_DECIDED",
        title=f"Bank Change {req.status.title()}",
        message=f"Your {req.change_type} change request #{req.id} was {req.status.lower()}.",
        entity_type="VENDOR_CHANGE_REQUEST",
        entity_id=req.id,
    )

    write_audit(
        db,
        actor_id=manager.id,
        action="CHANGE_REQUEST_DECIDED",
        entity_type="VENDOR_CHANGE_REQUEST",
        entity_id=req.id,
        details={"approve": payload.approve, "status": req.status},
    )
    db.commit()
    db.refresh(req)
    return _sanitize_change_request_for_out(req)


# --------------------------------------------- Used by routes: GET /api/v1/vendors/{vendor_id}/bank-details (vendors.py) [READ]
def get_unmasked_bank_details(
    db: Session, viewer: User, vendor_id: int, reason: str
) -> UnmaskedBankDetailsOut:
    cleaned = reason.strip()
    if len(cleaned) < 10:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="A reason of at least 10 characters is required to view unmasked bank details.",
            details=[{"field": "reason", "message": "Provide at least 10 characters."}],
        )

    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    plain = decrypt_bank_account(vendor.bank_account_number)
    write_audit(
        db,
        actor_id=viewer.id,
        action="BANK_DETAILS_VIEWED",
        entity_type="VENDOR",
        entity_id=vendor.id,
        details={"reason": cleaned},
    )
    db.commit()
    return UnmaskedBankDetailsOut(
        vendor_id=vendor.id,
        bank_name=vendor.bank_name,
        bank_account_number=plain,
    )


# ----------------------------------------- Used by routes: GET /api/v1/vendors/{vendor_id}/versions/compare (vendors.py) [READ]
def compare_vendor_versions(
    db: Session, vendor_id: int, from_version: int, to_version: int
) -> VersionCompareOut:
    v_from = db.scalar(
        select(VendorVersion).where(
            VendorVersion.vendor_id == vendor_id, VendorVersion.version_number == from_version
        )
    )
    v_to = db.scalar(
        select(VendorVersion).where(
            VendorVersion.vendor_id == vendor_id, VendorVersion.version_number == to_version
        )
    )
    if v_from is None or v_to is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor version not found.")

    keys = sorted(set(v_from.snapshot.keys()) | set(v_to.snapshot.keys()))
    diffs = [
        VersionDiffItemOut(
            field=k,
            old=v_from.snapshot.get(k),
            new=v_to.snapshot.get(k),
        )
        for k in keys
        if v_from.snapshot.get(k) != v_to.snapshot.get(k)
    ]
    return VersionCompareOut(
        entity_type="VENDOR",
        entity_id=vendor_id,
        from_version=from_version,
        to_version=to_version,
        differences=diffs,
    )


# ------------------------------------------------- Used by routes: POST /api/v1/admin/jobs/compliance-check (admin.py) [ACTION]
def run_compliance_check(db: Session, *, today: date | None = None) -> dict[str, int]:
    now = utc_now()
    check_date = today or now.date()
    warn_cutoff = check_date + timedelta(days=30)

    warned = 0
    restricted = 0
    deadline_reminders = 0

    active_vendors = list(
        db.scalars(
            select(Vendor).where(
                Vendor.status.in_([VendorStatus.ACTIVE.value, VendorStatus.APPROVED.value])
            )
        ).all()
    )
    for vendor in active_vendors:
        docs = _current_documents(db, vendor.id)
        expired_docs = [
            d
            for d in docs
            if d.document_type
            in (DocumentType.REGISTRATION_CERTIFICATE.value, DocumentType.TAX_CERTIFICATE.value)
            and d.expires_on is not None
            and d.expires_on <= check_date
        ]
        if expired_docs:
            from_status = vendor.status
            vendor.status = VendorStatus.RESTRICTED.value
            vendor.status_reason = f"Expired document(s): {', '.join(d.document_type for d in expired_docs)}"
            vendor.status_changed_at = now
            write_audit(
                db,
                actor_id=None,
                action="VENDOR_RESTRICTED",
                entity_type="VENDOR",
                entity_id=vendor.id,
                details={
                    "actor": "SYSTEM",
                    "from_status": from_status,
                    "to_status": VendorStatus.RESTRICTED.value,
                    "expired_docs": [d.document_type for d in expired_docs],
                },
            )
            notify_users(
                db,
                user_ids=get_vendor_user_ids(db, vendor.id, owners_only=True),
                event_type="VENDOR_RESTRICTED",
                title="Vendor Restricted — Expired Document",
                message=vendor.status_reason,
                entity_type="VENDOR",
                entity_id=vendor.id,
            )
            restricted += 1
            continue

        expiring_soon = [
            d
            for d in docs
            if d.document_type
            in (DocumentType.REGISTRATION_CERTIFICATE.value, DocumentType.TAX_CERTIFICATE.value)
            and d.expires_on is not None
            and check_date < d.expires_on <= warn_cutoff
            and d.expiry_warned_at is None
        ]
        if expiring_soon:
            for d in expiring_soon:
                d.expiry_warned_at = now
            notify_users(
                db,
                user_ids=get_vendor_user_ids(db, vendor.id, owners_only=True),
                event_type="DOCUMENT_EXPIRING_SOON",
                title="Document Expiring Within 30 Days",
                message=f"Renew expiring document(s): {', '.join(d.document_type for d in expiring_soon)}.",
                entity_type="VENDOR",
                entity_id=vendor.id,
            )
            warned += 1

    # 24-hour quotation deadline reminder for invited vendors without submitted quotes (P2-17)
    soon_cutoff = now + timedelta(hours=24)
    due_invs = list(
        db.scalars(
            select(Invitation)
            .join(Requirement, Requirement.id == Invitation.requirement_id)
            .where(
                Requirement.status == RequirementStatus.PUBLISHED.value,
                Requirement.quotation_deadline > now,
                Requirement.quotation_deadline <= soon_cutoff,
                Invitation.is_withdrawn == False,
                Invitation.deadline_reminded_at.is_(None),
            )
        ).all()
    )
    for inv in due_invs:
        has_submitted = db.scalar(
            select(Quotation.id).where(
                Quotation.invitation_id == inv.id,
                Quotation.status == QuotationStatus.SUBMITTED.value,
            )
        )
        if has_submitted is None:
            inv.deadline_reminded_at = now
            notify_users(
                db,
                user_ids=get_vendor_user_ids(db, inv.vendor_id, owners_only=True),
                event_type="DEADLINE_REMINDER_24H",
                title="Quotation Deadline Within 24 Hours",
                message=f"Requirement #{inv.requirement_id} closes within 24 hours and has no submitted bid.",
                entity_type="REQUIREMENT",
                entity_id=inv.requirement_id,
            )
            deadline_reminders += 1

    db.commit()
    return {
        "warned": warned,
        "restricted": restricted,
        "deadline_reminders": deadline_reminders,
    }
