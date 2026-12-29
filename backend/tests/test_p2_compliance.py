from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.encryption import is_encrypted_bank_value
from app.core.rbac import sync_user_roles
from app.core.security import create_access_token, hash_password
from app.dbmodel.enums import (
    ComplianceFinalDecision,
    ComplianceRecommendationDecision,
    DocumentDecision,
    UserRole,
    VendorMemberRole,
    VendorStatus,
)
from app.dbmodel.models import (
    AuditLog,
    Notification,
    User,
    Vendor,
    VendorMember,
    VendorVersion,
)
from app.services import compliance_service

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _mk_user(
    db: Session,
    email: str,
    role: UserRole,
    *,
    vendor_id: int | None = None,
    member_role: VendorMemberRole = VendorMemberRole.OWNER,
) -> tuple[User, str]:
    u = User(
        email=email,
        password_hash=hash_password("StrongPass123!"),
        full_name=email.split("@")[0],
        role=role.value,
        vendor_id=vendor_id,
        is_active=True,
        email_verified=True,
    )
    db.add(u)
    db.flush()
    sync_user_roles(db, u, [role.value])
    if vendor_id is not None:
        db.add(
            VendorMember(
                vendor_id=vendor_id,
                user_id=u.id,
                member_role=member_role.value,
                is_active=True,
            )
        )
    db.commit()
    db.refresh(u)
    return u, create_access_token(u.id)


def _onboard_vendor_to_under_verification(
    client: TestClient, db: Session, suffix: str
) -> tuple[int, str, str]:
    reg = client.post(
        "/api/v1/auth/register-vendor",
        json={
            "email": f"v{suffix}@vendor.com",
            "password": "StrongPass123!",
            "legal_name": f"Comp Vendor {suffix} Ltd",
        },
    )
    assert reg.status_code == 201
    vendor_id = reg.json()["vendor_id"]

    login = client.post(
        "/api/v1/auth/login",
        json={"email": f"v{suffix}@vendor.com", "password": "StrongPass123!"},
    )
    assert login.status_code == 200
    owner_tok = login.json()["access_token"]

    patch = client.patch(
        "/api/v1/vendors/me",
        headers=_auth(owner_tok),
        json={
            "version": 1,
            "registration_number": f"RC-{suffix}",
            "tax_id": f"TX100{suffix}",
            "organization_type": "PRIVATE_LIMITED",
            "address_line": "100 Compliance Way",
            "city": "Austin",
            "contact_name": "Alex Rivera",
            "business_email": f"biz{suffix}@vendor.com",
            "phone": f"+15552{suffix}",
            "bank_name": "First Compliance Bank",
            "bank_account_number": f"887766{suffix}",
            "declaration_accepted": True,
        },
    )
    assert patch.status_code == 200, patch.text

    future_exp = (date.today() + timedelta(days=90)).isoformat()
    doc_ids: dict[str, int] = {}
    for dt in ("REGISTRATION_CERTIFICATE", "TAX_CERTIFICATE", "BANK_PROOF"):
        up = client.post(
            "/api/v1/vendors/me/documents",
            headers=_auth(owner_tok),
            data={"document_type": dt, "expires_on": future_exp if dt != "BANK_PROOF" else ""},
            files={"file": (f"{dt.lower()}.pdf", PDF_BYTES, "application/pdf")},
        )
        assert up.status_code == 201, up.text
        doc_ids[dt] = up.json()["id"]

    sub = client.post("/api/v1/vendors/me/submit", headers=_auth(owner_tok))
    assert sub.status_code == 200

    _, ver_tok = _mk_user(db, f"ver{suffix}@vpcm.com", UserRole.VERIFICATION_OFFICER)
    start = client.post(f"/api/v1/vendors/{vendor_id}/start-verification", headers=_auth(ver_tok))
    assert start.status_code == 200

    for doc_id in doc_ids.values():
        dec = client.post(
            f"/api/v1/vendors/{vendor_id}/documents/{doc_id}/decision",
            headers=_auth(ver_tok),
            json={"decision": DocumentDecision.VERIFIED.value},
        )
        assert dec.status_code == 200

    return vendor_id, owner_tok, ver_tok


def test_two_step_vendor_decision_and_sod(client: TestClient, db: Session) -> None:
    vid, _, ver_tok = _onboard_vendor_to_under_verification(client, db, "600001")

    rec = client.post(
        f"/api/v1/vendors/{vid}/recommend",
        headers=_auth(ver_tok),
        json={
            "decision": ComplianceRecommendationDecision.APPROVE.value,
            "comment": "All documents and identity records look valid.",
        },
    )
    assert rec.status_code == 200
    assert rec.json()["status"] == VendorStatus.PENDING_COMPLIANCE_DECISION.value

    # Same verifier with extra Compliance Manager role cannot decide own verified vendor (403 SoD)
    ver_user = db.scalar(select(User).where(User.email == "ver600001@vpcm.com"))
    assert ver_user is not None
    sync_user_roles(
        db,
        ver_user,
        [UserRole.VERIFICATION_OFFICER.value, UserRole.COMPLIANCE_MANAGER.value],
    )
    db.commit()
    sod_res = client.post(
        f"/api/v1/vendors/{vid}/final-decision",
        headers=_auth(ver_tok),
        json={
            "decision": ComplianceFinalDecision.APPROVE.value,
            "comment": "Attempting self final approval should fail with SoD.",
        },
    )
    assert sod_res.status_code == 403
    assert sod_res.json()["error"]["code"] == "SEPARATION_OF_DUTY"

    _, cm_tok = _mk_user(db, "cm1@vpcm.com", UserRole.COMPLIANCE_MANAGER)
    # Override APPROVE -> REJECT requires >= 50 chars
    short_override = client.post(
        f"/api/v1/vendors/{vid}/final-decision",
        headers=_auth(cm_tok),
        json={"decision": ComplianceFinalDecision.REJECT.value, "comment": "Too short override."},
    )
    assert short_override.status_code == 422

    final_ok = client.post(
        f"/api/v1/vendors/{vid}/final-decision",
        headers=_auth(cm_tok),
        json={
            "decision": ComplianceFinalDecision.APPROVE.value,
            "comment": "Independent compliance check passed and confirmed.",
        },
    )
    assert final_ok.status_code == 200
    assert final_ok.json()["status"] == VendorStatus.ACTIVE.value


def test_two_step_return_to_verifier_and_override_reject(
    client: TestClient, db: Session
) -> None:
    vid, _, ver_tok = _onboard_vendor_to_under_verification(client, db, "600002")
    _, cm_tok = _mk_user(db, "cm2@vpcm.com", UserRole.COMPLIANCE_MANAGER)

    assert (
        client.post(
            f"/api/v1/vendors/{vid}/recommend",
            headers=_auth(ver_tok),
            json={"decision": "APPROVE", "comment": "Verified documents complete and readable."},
        ).status_code
        == 200
    )

    ret = client.post(
        f"/api/v1/vendors/{vid}/final-decision",
        headers=_auth(cm_tok),
        json={
            "decision": ComplianceFinalDecision.RETURN_TO_VERIFIER.value,
            "comment": "Please double check the corporate registration stamp date.",
        },
    )
    assert ret.status_code == 200
    assert ret.json()["status"] == VendorStatus.UNDER_VERIFICATION.value

    # Re-recommend approve, then override to REJECT with >= 50 char justification
    assert (
        client.post(
            f"/api/v1/vendors/{vid}/recommend",
            headers=_auth(ver_tok),
            json={"decision": "APPROVE", "comment": "Rechecked stamp and confirmed validity."},
        ).status_code
        == 200
    )
    rej = client.post(
        f"/api/v1/vendors/{vid}/final-decision",
        headers=_auth(cm_tok),
        json={
            "decision": ComplianceFinalDecision.REJECT.value,
            "comment": "Sanctions watchlist screening matched a beneficial owner so onboarding is rejected.",
        },
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == VendorStatus.REJECTED.value


def test_multi_user_vendor_invites_staff_permissions_and_removal(
    client: TestClient, db: Session
) -> None:
    _vid, owner_tok, _ = _onboard_vendor_to_under_verification(client, db, "600003")

    inv = client.post(
        "/api/v1/vendors/me/members",
        headers=_auth(owner_tok),
        json={"email": "staffmember@vendor.com", "member_role": "STAFF"},
    )
    assert inv.status_code == 201
    invite_token = inv.json()["invite_token"]

    acc = client.post(
        "/api/v1/auth/accept-invite",
        json={
            "token": invite_token,
            "full_name": "Vendor Staff One",
            "password": "StrongStaffPass99!",
        },
    )
    assert acc.status_code == 201
    staff_tok = acc.json()["access_token"]
    assert acc.json()["user"]["member_role"] == "STAFF"

    # STAFF cannot invite or remove members (403)
    assert (
        client.post(
            "/api/v1/vendors/me/members",
            headers=_auth(staff_tok),
            json={"email": "another@vendor.com", "member_role": "STAFF"},
        ).status_code
        == 403
    )

    members = client.get("/api/v1/vendors/me/members", headers=_auth(owner_tok)).json()
    assert len(members) == 2
    owner_member = next(m for m in members if m["member_role"] == "OWNER")
    staff_member = next(m for m in members if m["member_role"] == "STAFF")

    # Cannot remove last OWNER
    assert (
        client.delete(
            f"/api/v1/vendors/me/members/{owner_member['id']}", headers=_auth(owner_tok)
        ).status_code
        == 409
    )

    # Remove STAFF -> access immediately revoked
    assert (
        client.delete(
            f"/api/v1/vendors/me/members/{staff_member['id']}", headers=_auth(owner_tok)
        ).status_code
        == 204
    )
    assert client.get("/api/v1/vendors/me", headers=_auth(staff_tok)).status_code == 401


def test_staff_blocked_from_bank_edit_and_submit_on_draft(
    client: TestClient, db: Session
) -> None:
    vid, owner_tok, _ = _onboard_vendor_to_under_verification(client, db, "600004")
    # Put back in DRAFT via DB for edit test
    v = db.get(Vendor, vid)
    assert v is not None
    v.status = VendorStatus.DRAFT.value
    db.commit()

    inv = client.post(
        "/api/v1/vendors/me/members",
        headers=_auth(owner_tok),
        json={"email": "draftstaff@vendor.com", "member_role": "STAFF"},
    )
    staff_tok = client.post(
        "/api/v1/auth/accept-invite",
        json={
            "token": inv.json()["invite_token"],
            "full_name": "Draft Staff",
            "password": "StrongStaffPass88!",
        },
    ).json()["access_token"]

    # Staff can update address
    ok_edit = client.patch(
        "/api/v1/vendors/me",
        headers=_auth(staff_tok),
        json={"version": v.version, "city": "Dallas"},
    )
    assert ok_edit.status_code == 200

    # Staff cannot update bank account
    bad_bank = client.patch(
        "/api/v1/vendors/me",
        headers=_auth(staff_tok),
        json={"version": ok_edit.json()["version"], "bank_account_number": "1122334455"},
    )
    assert bad_bank.status_code == 403

    # Staff cannot submit vendor profile
    assert client.post("/api/v1/vendors/me/submit", headers=_auth(staff_tok)).status_code == 403


def test_compliance_expiry_warning_restriction_and_renewal(
    client: TestClient, db: Session
) -> None:
    vid, owner_tok, ver_tok = _onboard_vendor_to_under_verification(client, db, "600005")
    _, cm_tok = _mk_user(db, "cm5@vpcm.com", UserRole.COMPLIANCE_MANAGER)
    client.post(
        f"/api/v1/vendors/{vid}/recommend",
        headers=_auth(ver_tok),
        json={"decision": "APPROVE", "comment": "All three documents verified clean."},
    )
    client.post(
        f"/api/v1/vendors/{vid}/final-decision",
        headers=_auth(cm_tok),
        json={"decision": "APPROVE", "comment": "Compliance approved active vendor."},
    )

    # 30-day warning triggers when run at 70 days ahead (since expiry is today + 90)
    warn_summary = compliance_service.run_compliance_check(
        db, today=date.today() + timedelta(days=70)
    )
    assert warn_summary["warned"] >= 1
    warn_note = db.scalar(
        select(Notification).where(Notification.event_type == "DOCUMENT_EXPIRING_SOON")
    )
    assert warn_note is not None

    # Restriction triggers when run at expiry date (today + 90)
    restrict_summary = compliance_service.run_compliance_check(
        db, today=date.today() + timedelta(days=90)
    )
    assert restrict_summary["restricted"] == 1
    assert client.get(f"/api/v1/vendors/{vid}", headers=_auth(cm_tok)).json()["status"] == "RESTRICTED"

    # Renew both expiring documents -> auto-reinstates when verified
    new_exp = (date.today() + timedelta(days=365)).isoformat()
    for dt in ("REGISTRATION_CERTIFICATE", "TAX_CERTIFICATE"):
        up = client.post(
            "/api/v1/vendors/me/documents",
            headers=_auth(owner_tok),
            data={"document_type": dt, "expires_on": new_exp},
            files={"file": (f"{dt.lower()}_renew.pdf", PDF_BYTES, "application/pdf")},
        )
        assert up.status_code == 201, up.text
        doc_id = up.json()["id"]
        dec = client.post(
            f"/api/v1/vendors/{vid}/documents/{doc_id}/decision",
            headers=_auth(ver_tok),
            json={"decision": "VERIFIED"},
        )
        assert dec.status_code == 200, dec.text

    refreshed = client.get(f"/api/v1/vendors/{vid}", headers=_auth(cm_tok)).json()
    assert refreshed["status"] == VendorStatus.ACTIVE.value


def test_suspend_reinstate_and_admin_job_trigger(client: TestClient, db: Session) -> None:
    vid, _, ver_tok = _onboard_vendor_to_under_verification(client, db, "600006")
    _, cm_tok = _mk_user(db, "cm6@vpcm.com", UserRole.COMPLIANCE_MANAGER)
    _, admin_tok = _mk_user(db, "admin6@vpcm.com", UserRole.ADMIN)
    client.post(
        f"/api/v1/vendors/{vid}/recommend",
        headers=_auth(ver_tok),
        json={"decision": "APPROVE", "comment": "All three documents verified clean."},
    )
    client.post(
        f"/api/v1/vendors/{vid}/final-decision",
        headers=_auth(cm_tok),
        json={"decision": "APPROVE", "comment": "Compliance approved active vendor."},
    )

    susp = client.post(
        f"/api/v1/vendors/{vid}/suspend",
        headers=_auth(cm_tok),
        json={"reason": "Temporary compliance hold pending updated beneficial ownership form."},
    )
    assert susp.status_code == 200
    assert susp.json()["status"] == VendorStatus.SUSPENDED.value

    rein = client.post(
        f"/api/v1/vendors/{vid}/reinstate",
        headers=_auth(cm_tok),
        json={"reason": "Updated beneficial ownership documentation verified and cleared."},
    )
    assert rein.status_code == 200
    assert rein.json()["status"] == VendorStatus.ACTIVE.value

    job_res = client.post("/api/v1/admin/jobs/compliance-check", headers=_auth(admin_tok))
    assert job_res.status_code == 200
    assert set(job_res.json().keys()) == {"warned", "restricted", "deadline_reminders"}


def test_profile_and_bank_change_requests_and_unmasked_audit(
    client: TestClient, db: Session
) -> None:
    vid, owner_tok, ver_tok = _onboard_vendor_to_under_verification(client, db, "600007")
    _, cm_tok = _mk_user(db, "cm7@vpcm.com", UserRole.COMPLIANCE_MANAGER)
    _, sf_tok = _mk_user(db, "sf7@vpcm.com", UserRole.SENIOR_FINANCE_APPROVER)
    client.post(
        f"/api/v1/vendors/{vid}/recommend",
        headers=_auth(ver_tok),
        json={"decision": "APPROVE", "comment": "All three documents verified clean."},
    )
    client.post(
        f"/api/v1/vendors/{vid}/final-decision",
        headers=_auth(cm_tok),
        json={"decision": "APPROVE", "comment": "Compliance approved active vendor."},
    )

    # 1. Profile change applied immediately upon verifier approval
    prof_cr = client.post(
        "/api/v1/vendors/me/change-requests",
        headers=_auth(owner_tok),
        json={"change_type": "PROFILE", "city": "San Antonio", "contact_name": "Jordan Lee"},
    )
    assert prof_cr.status_code == 201
    p_id = prof_cr.json()["id"]
    p_ver = client.post(
        f"/api/v1/vendors/change-requests/{p_id}/verify",
        headers=_auth(ver_tok),
        json={"approve": True, "comment": "Contact update confirmed against domain email."},
    )
    assert p_ver.status_code == 200
    assert p_ver.json()["status"] == "APPROVED"
    assert client.get(f"/api/v1/vendors/{vid}", headers=_auth(cm_tok)).json()["city"] == "San Antonio"

    # 2. Bank change needs new BANK_PROOF + Verifier + Compliance Manager
    bp = client.post(
        "/api/v1/vendors/me/documents",
        headers=_auth(owner_tok),
        data={"document_type": "BANK_PROOF"},
        files={"file": ("new_bank.pdf", PDF_BYTES, "application/pdf")},
    )
    assert bp.status_code == 201
    new_bp_id = bp.json()["id"]

    bank_cr = client.post(
        "/api/v1/vendors/me/change-requests",
        headers=_auth(owner_tok),
        json={
            "change_type": "BANK",
            "bank_name": "Metro Treasury Bank",
            "bank_account_number": "999988887777",
            "bank_proof_document_id": new_bp_id,
        },
    )
    assert bank_cr.status_code == 201
    b_id = bank_cr.json()["id"]

    b_ver = client.post(
        f"/api/v1/vendors/change-requests/{b_id}/verify",
        headers=_auth(ver_tok),
        json={"approve": True, "comment": "New bank proof letter matches company name."},
    )
    assert b_ver.status_code == 200
    assert b_ver.json()["status"] == "PENDING_COMPLIANCE"

    # Old bank still active until Compliance Manager decides
    before_cm = client.get(f"/api/v1/vendors/{vid}", headers=_auth(cm_tok)).json()
    assert before_cm["bank_account_number"] == "****0007"

    b_dec = client.post(
        f"/api/v1/vendors/change-requests/{b_id}/decide",
        headers=_auth(cm_tok),
        json={"approve": True, "comment": "Dual control bank change verified and approved."},
    )
    assert b_dec.status_code == 200
    assert b_dec.json()["status"] == "APPROVED"

    after_cm = client.get(f"/api/v1/vendors/{vid}", headers=_auth(cm_tok)).json()
    assert after_cm["bank_account_number"] == "****7777"
    db_vendor = db.get(Vendor, vid)
    assert db_vendor is not None
    assert is_encrypted_bank_value(db_vendor.bank_account_number)
    assert "999988887777" not in (db_vendor.bank_account_number or "")

    # Senior Finance unmasked view + audited reason
    unmasked = client.get(
        f"/api/v1/vendors/{vid}/bank-details?reason=Invoice+payout+settlement+audit+check",
        headers=_auth(sf_tok),
    )
    assert unmasked.status_code == 200
    assert unmasked.json()["bank_account_number"] == "999988887777"
    assert (
        client.get(
            f"/api/v1/vendors/{vid}/bank-details?reason=Should+not+be+allowed",
            headers=_auth(ver_tok),
        ).status_code
        == 403
    )

    # Full account never stored in audit_logs or vendor_versions
    bank_audit = db.scalar(select(AuditLog).where(AuditLog.action == "BANK_DETAILS_VIEWED"))
    assert bank_audit is not None
    assert "999988887777" not in str(bank_audit.details)
    versions = db.scalars(select(VendorVersion).where(VendorVersion.vendor_id == vid)).all()
    assert len(versions) >= 3
    for ver in versions:
        assert "999988887777" not in str(ver.snapshot)

    cmp_res = client.get(
        f"/api/v1/vendors/{vid}/versions/compare?from=1&to={versions[-1].version_number}",
        headers=_auth(cm_tok),
    )
    assert cmp_res.status_code == 200
    assert len(cmp_res.json()["differences"]) >= 1


def test_compliance_manager_activates_direct_approved_vendor(
    client: TestClient, db: Session
) -> None:
    vid, _, ver_tok = _onboard_vendor_to_under_verification(client, db, "700007")
    _, cm_tok = _mk_user(db, "cm7@vpcm.com", UserRole.COMPLIANCE_MANAGER)

    direct = client.post(f"/api/v1/vendors/{vid}/approve", headers=_auth(ver_tok))
    assert direct.status_code == 200
    assert direct.json()["status"] == VendorStatus.APPROVED.value

    act = client.post(
        f"/api/v1/vendors/{vid}/reinstate",
        headers=_auth(cm_tok),
        json={"reason": "Compliance review completed; activating approved vendor."},
    )
    assert act.status_code == 200, act.text
    assert act.json()["status"] == VendorStatus.ACTIVE.value
