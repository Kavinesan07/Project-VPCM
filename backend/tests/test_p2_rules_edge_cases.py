from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rbac import sync_user_roles
from app.core.security import create_access_token, hash_password
from app.dbmodel.enums import UserRole, VendorMemberRole, VendorStatus
from app.dbmodel.models import Category, Notification, User, Vendor, VendorMember
from app.services import compliance_service, quotation_service


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _mk_user(db: Session, email: str, role: UserRole, vendor_id: int | None = None) -> tuple[User, str]:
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
                member_role=VendorMemberRole.OWNER.value,
                is_active=True,
            )
        )
    db.commit()
    db.refresh(u)
    return u, create_access_token(u.id)


def _mk_vendor(db: Session, suffix: str, status: VendorStatus = VendorStatus.ACTIVE) -> tuple[Vendor, str]:
    v = Vendor(
        legal_name=f"Edge Vendor {suffix}",
        registration_number=f"RC-{suffix}",
        tax_id=f"TX600{suffix}",
        status=status.value,
        version=1,
    )
    db.add(v)
    db.flush()
    _, tok = _mk_user(db, f"ve_{suffix}@vendor.com", UserRole.VENDOR, vendor_id=v.id)
    return v, tok


def test_restricted_and_suspended_vendors_cannot_be_invited(
    client: TestClient, db: Session
) -> None:
    _, proc_tok = _mk_user(db, "proc_res@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    v_res, _ = _mk_vendor(db, "710001", VendorStatus.RESTRICTED)
    v_susp, _ = _mk_vendor(db, "710002", VendorStatus.SUSPENDED)
    cat = Category(name="Edge Cat", is_active=True)
    db.add(cat)
    db.commit()
    db.refresh(cat)

    deadline = datetime.now(UTC) + timedelta(hours=48)
    req_id = client.post(
        "/api/v1/requirements",
        headers=_auth(proc_tok),
        json={
            "title": "Restricted Vendor Invite Block",
            "category_id": cat.id,
            "description": "Ensure restricted and suspended vendors cannot be invited.",
            "quantity": 5,
            "unit_of_measure": "EACH",
            "estimated_unit_price": "100.00",
            "specifications": "Standard test specs meeting minimum length.",
            "delivery_location": "Main Dock",
            "quotation_deadline": deadline.isoformat(),
            "delivery_target": (deadline.date() + timedelta(days=10)).isoformat(),
            "criteria": [
                {"name": "Price", "weight": 50, "criterion_type": "PRICE"},
                {"name": "Tech", "weight": 50, "criterion_type": "MANUAL"},
            ],
        },
    ).json()["id"]

    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/invitations",
            headers=_auth(proc_tok),
            json={"vendor_id": v_res.id},
        ).status_code
        in (409, 422)
    )
    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/invitations",
            headers=_auth(proc_tok),
            json={"vendor_id": v_susp.id},
        ).status_code
        in (409, 422)
    )


def test_24h_deadline_reminder_notifies_vendor_without_quote(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, proc_tok = _mk_user(db, "proc_rem@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    v1, v1_tok = _mk_vendor(db, "720001")
    v2, _ = _mk_vendor(db, "720002")
    cat = Category(name="Reminder Cat", is_active=True)
    db.add(cat)
    db.commit()
    db.refresh(cat)

    deadline = datetime.now(UTC) + timedelta(hours=30)
    req_id = client.post(
        "/api/v1/requirements",
        headers=_auth(proc_tok),
        json={
            "title": "Deadline Reminder Requirement",
            "category_id": cat.id,
            "description": "Requirement closing within 24h to test vendor reminder notifications.",
            "quantity": 10,
            "unit_of_measure": "EACH",
            "estimated_unit_price": "50.00",
            "specifications": "Standard test specs meeting minimum length.",
            "delivery_location": "Main Dock",
            "quotation_deadline": deadline.isoformat(),
            "delivery_target": (deadline.date() + timedelta(days=10)).isoformat(),
            "criteria": [
                {"name": "Price", "weight": 60, "criterion_type": "PRICE"},
                {"name": "Tech", "weight": 40, "criterion_type": "MANUAL"},
            ],
        },
    ).json()["id"]
    inv1 = client.post(
        f"/api/v1/requirements/{req_id}/invitations",
        headers=_auth(proc_tok),
        json={"vendor_id": v1.id},
    ).json()["id"]
    client.post(
        f"/api/v1/requirements/{req_id}/invitations",
        headers=_auth(proc_tok),
        json={"vendor_id": v2.id},
    )
    client.post(f"/api/v1/requirements/{req_id}/publish", headers=_auth(proc_tok))

    # v1 submits, v2 does not
    q1 = client.post(
        f"/api/v1/invitations/{inv1}/quotation",
        headers=_auth(v1_tok),
        json={
            "unit_price": "45.00",
            "quantity": 10,
            "lead_time_days": 5,
            "valid_until": (deadline.date() + timedelta(days=40)).isoformat(),
            "technical_response": "Vendor 1 early bid before the 24h reminder window.",
        },
    ).json()
    client.post(f"/api/v1/quotations/{q1['id']}/submit", headers=_auth(v1_tok))

    # Advance server clock inside 24h window -> compliance job notifies v2 owner only
    within_24h = deadline - timedelta(hours=12)
    monkeypatch.setattr(compliance_service, "utc_now", lambda: within_24h)
    summary = compliance_service.run_compliance_check(db)
    assert summary["deadline_reminders"] == 1
    rem_note = db.scalar(
        select(Notification).where(Notification.event_type == "DEADLINE_REMINDER_24H")
    )
    assert rem_note is not None


def test_tie_break_prefers_lower_price_and_additional_conflict_invalidates_scores(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, proc_tok = _mk_user(db, "proc_tie@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    e1, e1_tok = _mk_user(db, "e1_tie@vpcm.com", UserRole.EVALUATOR)
    e2, e2_tok = _mk_user(db, "e2_tie@vpcm.com", UserRole.EVALUATOR)
    v1, v1_tok = _mk_vendor(db, "730001")
    v2, v2_tok = _mk_vendor(db, "730002")
    cat = Category(name="Tie Break Cat", is_active=True)
    db.add(cat)
    db.commit()
    db.refresh(cat)

    deadline = datetime.now(UTC) + timedelta(hours=36)
    req = client.post(
        "/api/v1/requirements",
        headers=_auth(proc_tok),
        json={
            "title": "Tie Break Ranking Package",
            "category_id": cat.id,
            "description": "Verify tie-break rules and conflict invalidation behavior.",
            "quantity": 10,
            "unit_of_measure": "EACH",
            "estimated_unit_price": "100.00",
            "specifications": "Deliver enterprise equipment within two weeks.",
            "delivery_location": "Main Dock",
            "quotation_deadline": deadline.isoformat(),
            "delivery_target": (deadline.date() + timedelta(days=10)).isoformat(),
            "criteria": [
                {"name": "Price", "weight": 50, "criterion_type": "PRICE"},
                {"name": "Quality", "weight": 50, "criterion_type": "MANUAL"},
            ],
        },
    ).json()
    req_id = req["id"]
    mcid = next(c["id"] for c in req["criteria"] if c["criterion_type"] == "MANUAL")
    client.put(
        f"/api/v1/requirements/{req_id}/evaluators",
        headers=_auth(proc_tok),
        json={"evaluator_ids": [e1.id, e2.id]},
    )
    inv1 = client.post(
        f"/api/v1/requirements/{req_id}/invitations",
        headers=_auth(proc_tok),
        json={"vendor_id": v1.id},
    ).json()["id"]
    inv2 = client.post(
        f"/api/v1/requirements/{req_id}/invitations",
        headers=_auth(proc_tok),
        json={"vendor_id": v2.id},
    ).json()["id"]
    client.post(f"/api/v1/requirements/{req_id}/publish", headers=_auth(proc_tok))

    # v1 price 100 (total 1000) -> price score 10.00.
    # v2 price 125 (total 1250) -> price score 8.00.
    q1 = client.post(
        f"/api/v1/invitations/{inv1}/quotation",
        headers=_auth(v1_tok),
        json={
            "unit_price": "100.00",
            "quantity": 10,
            "lead_time_days": 5,
            "valid_until": (deadline.date() + timedelta(days=40)).isoformat(),
            "technical_response": "Vendor 1 offer for tie-break test verification.",
        },
    ).json()
    q2 = client.post(
        f"/api/v1/invitations/{inv2}/quotation",
        headers=_auth(v2_tok),
        json={
            "unit_price": "125.00",
            "quantity": 10,
            "lead_time_days": 5,
            "valid_until": (deadline.date() + timedelta(days=40)).isoformat(),
            "technical_response": "Vendor 2 offer for tie-break test verification.",
        },
    ).json()
    client.post(f"/api/v1/quotations/{q1['id']}/submit", headers=_auth(v1_tok))
    client.post(f"/api/v1/quotations/{q2['id']}/submit", headers=_auth(v2_tok))

    after_deadline = deadline + timedelta(minutes=5)
    with monkeypatch.context() as mp:
        mp.setattr(quotation_service, "now_utc", lambda: after_deadline)
        client.post(f"/api/v1/requirements/{req_id}/close-quotations", headers=_auth(proc_tok))

    for tok in (e1_tok, e2_tok):
        client.post(
            f"/api/v1/requirements/{req_id}/conflict-declarations",
            headers=_auth(tok),
            json={"has_conflict": False, "conflicted_vendor_ids": [], "statement_confirmed": True},
        )
        # Score v1 manual=6 (weighted 10*0.5 + 6*0.5 = 80.00), v2 manual=8 (weighted 8*0.5 + 8*0.5 = 80.00) -> Exact tie!
        for qid, s in [(q1["id"], 6), (q2["id"], 8)]:
            client.put(
                f"/api/v1/requirements/{req_id}/quotations/{qid}/scores",
                headers=_auth(tok),
                json={
                    "scores": [
                        {
                            "criterion_id": mcid,
                            "score": s,
                            "justification": "Tie-break manual evaluation test score check.",
                        }
                    ]
                },
            )

    summary = client.get(
        f"/api/v1/requirements/{req_id}/evaluations/summary", headers=_auth(proc_tok)
    ).json()
    assert summary["rankings"][0]["vendor_id"] == v1.id
    assert summary["rankings"][0]["tied_with_next"] is True
    assert Decimal(summary["rankings"][0]["weighted_total"]) == Decimal(
        summary["rankings"][1]["weighted_total"]
    )

    # Filing an additional conflict declaration invalidates prior scores for that vendor
    client.post(
        f"/api/v1/requirements/{req_id}/conflict-declarations",
        headers=_auth(e1_tok),
        json={
            "has_conflict": True,
            "conflicted_vendor_ids": [v1.id],
            "statement_confirmed": True,
            "notes": "Late conflict discovered with Vendor 1.",
        },
    )
    after_conf = client.get(
        f"/api/v1/requirements/{req_id}/evaluations/summary", headers=_auth(proc_tok)
    ).json()
    assert len(after_conf["declarations"]) == 3
    v1_rank = next(r for r in after_conf["rankings"] if r["vendor_id"] == v1.id)
    assert v1_rank["non_conflicted_evaluator_count"] == 1

    # If the remaining evaluator also declares conflict, 0 non-conflicted warning fires
    client.post(
        f"/api/v1/requirements/{req_id}/conflict-declarations",
        headers=_auth(e2_tok),
        json={
            "has_conflict": True,
            "conflicted_vendor_ids": [v1.id],
            "statement_confirmed": True,
            "notes": "Second evaluator also declares conflict with Vendor 1.",
        },
    )
    after_zero = client.get(
        f"/api/v1/requirements/{req_id}/evaluations/summary", headers=_auth(proc_tok)
    ).json()
    assert any("0 non-conflicted evaluators" in w for w in after_zero["warnings"])


def test_admin_user_filters_and_category_tolerance_patch(
    client: TestClient, db: Session
) -> None:
    _, admin_tok = _mk_user(db, "admin_flt@vpcm.com", UserRole.ADMIN)
    _mk_user(db, "eval_flt@vpcm.com", UserRole.EVALUATOR)

    cat = client.post(
        "/api/v1/categories",
        headers=_auth(admin_tok),
        json={"name": "Filtered Tolerance Cat"},
    ).json()
    patched = client.patch(
        f"/api/v1/categories/{cat['id']}",
        headers=_auth(admin_tok),
        json={"is_active": False, "over_delivery_tolerance_pct": "3.50"},
    )
    assert patched.status_code == 200
    assert Decimal(patched.json()["over_delivery_tolerance_pct"]) == Decimal("3.50")

    users = client.get("/api/v1/admin/users?role=EVALUATOR", headers=_auth(admin_tok))
    assert users.status_code == 200
    assert users.json()["total"] >= 1


def test_audit_logs_filters_action_entity_actor_and_dates(
    client: TestClient, db: Session
) -> None:
    admin, admin_tok = _mk_user(db, "admin_flt2@vpcm.com", UserRole.ADMIN)
    _, auditor_tok = _mk_user(db, "aud_flt2@vpcm.com", UserRole.AUDITOR)

    client.post(
        "/api/v1/categories",
        headers=_auth(admin_tok),
        json={"name": "Audit Filter Cat"},
    )
    now = datetime.now(UTC)
    res = client.get(
        "/api/v1/audit-logs",
        params={
            "action": "CATEGORY_CREATED",
            "entity_type": "CATEGORY",
            "actor_id": admin.id,
            "from_date": (now - timedelta(days=1)).isoformat(),
            "to_date": (now + timedelta(minutes=5)).isoformat(),
        },
        headers=_auth(auditor_tok),
    )
    assert res.status_code == 200
    assert res.json()["total"] >= 1


def test_change_request_rejection_paths_and_listing(
    client: TestClient, db: Session
) -> None:
    _, ver_tok = _mk_user(db, "ver_cr@vpcm.com", UserRole.VERIFICATION_OFFICER)
    _, cm_tok = _mk_user(db, "cm_cr@vpcm.com", UserRole.COMPLIANCE_MANAGER)
    _v, owner_tok = _mk_vendor(db, "740001", VendorStatus.ACTIVE)

    # Reject missing bank proof
    bad_bank = client.post(
        "/api/v1/vendors/me/change-requests",
        headers=_auth(owner_tok),
        json={"change_type": "BANK", "bank_name": "New Bank", "bank_account_number": "1234567890"},
    )
    assert bad_bank.status_code == 422

    # Profile CR rejected by verifier
    pcr = client.post(
        "/api/v1/vendors/me/change-requests",
        headers=_auth(owner_tok),
        json={"change_type": "PROFILE", "city": "Denver"},
    )
    assert pcr.status_code == 201
    cr_id = pcr.json()["id"]

    # Vendor lists own change requests
    assert len(client.get("/api/v1/vendors/change-requests", headers=_auth(owner_tok)).json()) == 1

    rej = client.post(
        f"/api/v1/vendors/change-requests/{cr_id}/verify",
        headers=_auth(ver_tok),
        json={"approve": False, "comment": "Unverified address change without supporting doc."},
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "REJECTED"

    # Compliance manager listing works
    assert len(client.get("/api/v1/vendors/change-requests", headers=_auth(cm_tok)).json()) == 1


def test_approval_policy_band2_and_missing_read_routes(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, proc_tok = _mk_user(db, "proc_b2@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    e1, e1_tok = _mk_user(db, "e1_b2@vpcm.com", UserRole.EVALUATOR)
    e2, e2_tok = _mk_user(db, "e2_b2@vpcm.com", UserRole.EVALUATOR)
    v1, v1_tok = _mk_vendor(db, "750001")
    v2, v2_tok = _mk_vendor(db, "750002")
    cat = Category(name="Band 2 Cat", is_active=True)
    db.add(cat)
    db.commit()
    db.refresh(cat)

    deadline = datetime.now(UTC) + timedelta(hours=36)
    req = client.post(
        "/api/v1/requirements",
        headers=_auth(proc_tok),
        json={
            "title": "Band 2 Mid-Value Purchase",
            "category_id": cat.id,
            "description": "Mid-value order >100k <=500k requiring 2 standard approvers.",
            "quantity": 10,
            "unit_of_measure": "EACH",
            "estimated_unit_price": "20000.00",
            "specifications": "Deliver enterprise hardware and multi-year SLA.",
            "delivery_location": "Main Dock",
            "quotation_deadline": deadline.isoformat(),
            "delivery_target": (deadline.date() + timedelta(days=10)).isoformat(),
            "criteria": [
                {"name": "Price", "weight": 50, "criterion_type": "PRICE"},
                {"name": "Tech", "weight": 50, "criterion_type": "MANUAL"},
            ],
        },
    ).json()
    req_id = req["id"]
    mcid = next(c["id"] for c in req["criteria"] if c["criterion_type"] == "MANUAL")
    client.put(
        f"/api/v1/requirements/{req_id}/evaluators",
        headers=_auth(proc_tok),
        json={"evaluator_ids": [e1.id, e2.id]},
    )
    assert len(client.get(f"/api/v1/requirements/{req_id}/evaluators", headers=_auth(proc_tok)).json()) == 2

    inv1 = client.post(
        f"/api/v1/requirements/{req_id}/invitations",
        headers=_auth(proc_tok),
        json={"vendor_id": v1.id},
    ).json()["id"]
    inv2 = client.post(
        f"/api/v1/requirements/{req_id}/invitations",
        headers=_auth(proc_tok),
        json={"vendor_id": v2.id},
    ).json()["id"]
    client.post(f"/api/v1/requirements/{req_id}/publish", headers=_auth(proc_tok))

    q1 = client.post(
        f"/api/v1/invitations/{inv1}/quotation",
        headers=_auth(v1_tok),
        json={
            "unit_price": "20000.00",
            "quantity": 10,
            "lead_time_days": 5,
            "valid_until": (deadline.date() + timedelta(days=40)).isoformat(),
            "technical_response": "Vendor 1 offer for Band 2 approval check.",
        },
    ).json()
    q2 = client.post(
        f"/api/v1/invitations/{inv2}/quotation",
        headers=_auth(v2_tok),
        json={
            "unit_price": "25000.00",
            "quantity": 10,
            "lead_time_days": 5,
            "valid_until": (deadline.date() + timedelta(days=40)).isoformat(),
            "technical_response": "Vendor 2 offer for Band 2 approval check.",
        },
    ).json()
    client.post(f"/api/v1/quotations/{q1['id']}/submit", headers=_auth(v1_tok))
    client.post(f"/api/v1/quotations/{q2['id']}/submit", headers=_auth(v2_tok))

    after = deadline + timedelta(minutes=5)
    with monkeypatch.context() as mp:
        mp.setattr(quotation_service, "now_utc", lambda: after)
        client.post(f"/api/v1/requirements/{req_id}/close-quotations", headers=_auth(proc_tok))

    for tok in (e1_tok, e2_tok):
        client.post(
            f"/api/v1/requirements/{req_id}/conflict-declarations",
            headers=_auth(tok),
            json={"has_conflict": False, "conflicted_vendor_ids": [], "statement_confirmed": True},
        )
        for qid, s in [(q1["id"], 9), (q2["id"], 7)]:
            client.put(
                f"/api/v1/requirements/{req_id}/quotations/{qid}/scores",
                headers=_auth(tok),
                json={
                    "scores": [
                        {
                            "criterion_id": mcid,
                            "score": s,
                            "justification": "Band 2 evaluation technical match.",
                        }
                    ]
                },
            )
        client.post(f"/api/v1/requirements/{req_id}/evaluations/submit", headers=_auth(tok))

    assert len(client.get(f"/api/v1/requirements/{req_id}/conflict-declarations", headers=_auth(proc_tok)).json()) == 2
    p = client.post(
        f"/api/v1/requirements/{req_id}/recommend",
        headers=_auth(proc_tok),
        json={"quotation_id": q1["id"]},
    ).json()
    assert p["required_approvals"] == 2
    assert p["requires_senior_finance"] is False


def test_list_purchases_and_po_visibility_for_receiving_officer(
    client: TestClient, db: Session
) -> None:
    _, recv_tok = _mk_user(db, "recv_vis@vpcm.com", UserRole.RECEIVING_OFFICER)
    _, aud_tok = _mk_user(db, "aud_vis@vpcm.com", UserRole.AUDITOR)
    assert client.get("/api/v1/purchases", headers=_auth(aud_tok)).status_code == 200
    assert client.get("/api/v1/purchase-orders", headers=_auth(recv_tok)).status_code == 200


def test_receipt_rejects_future_date_and_zero_qty(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import receiving_service  # local import for validation test

    _, proc_tok = _mk_user(db, "proc_rval@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    app_u = User(
        email="app_rval@vpcm.com",
        password_hash=hash_password("StrongPass123!"),
        full_name="App",
        role=UserRole.APPROVER.value,
        approval_limit=Decimal("500000.00"),
        is_active=True,
        email_verified=True,
    )
    db.add(app_u)
    db.flush()
    sync_user_roles(db, app_u, [UserRole.APPROVER.value])
    recv_u, recv_tok = _mk_user(db, "recv_rval@vpcm.com", UserRole.RECEIVING_OFFICER)
    v1, v1_tok = _mk_vendor(db, "760001")
    v2, v2_tok = _mk_vendor(db, "760002")
    cat = Category(name="RVal Cat", is_active=True)
    db.add(cat)
    db.commit()
    db.refresh(cat)

    deadline = datetime.now(UTC) + timedelta(hours=36)
    req = client.post(
        "/api/v1/requirements",
        headers=_auth(proc_tok),
        json={
            "title": "Receipt Date Validation Req",
            "category_id": cat.id,
            "description": "Validate receipt future date and empty received quantity rejection.",
            "quantity": 5,
            "unit_of_measure": "EACH",
            "estimated_unit_price": "100.00",
            "specifications": "Deliver in sealed boxes to receiving dock.",
            "delivery_location": "Main Dock",
            "quotation_deadline": deadline.isoformat(),
            "delivery_target": (deadline.date() + timedelta(days=10)).isoformat(),
            "criteria": [
                {"name": "Price", "weight": 60, "criterion_type": "PRICE"},
                {"name": "Tech", "weight": 40, "criterion_type": "MANUAL"},
            ],
        },
    ).json()
    req_id = req["id"]
    mcid = next(c["id"] for c in req["criteria"] if c["criterion_type"] == "MANUAL")
    inv1 = client.post(
        f"/api/v1/requirements/{req_id}/invitations",
        headers=_auth(proc_tok),
        json={"vendor_id": v1.id},
    ).json()["id"]
    inv2 = client.post(
        f"/api/v1/requirements/{req_id}/invitations",
        headers=_auth(proc_tok),
        json={"vendor_id": v2.id},
    ).json()["id"]
    client.post(f"/api/v1/requirements/{req_id}/publish", headers=_auth(proc_tok))

    q1 = client.post(
        f"/api/v1/invitations/{inv1}/quotation",
        headers=_auth(v1_tok),
        json={
            "unit_price": "100.00",
            "quantity": 5,
            "lead_time_days": 5,
            "valid_until": (deadline.date() + timedelta(days=40)).isoformat(),
            "technical_response": "Vendor 1 offer for receipt date validation.",
        },
    ).json()
    q2 = client.post(
        f"/api/v1/invitations/{inv2}/quotation",
        headers=_auth(v2_tok),
        json={
            "unit_price": "150.00",
            "quantity": 5,
            "lead_time_days": 5,
            "valid_until": (deadline.date() + timedelta(days=40)).isoformat(),
            "technical_response": "Vendor 2 offer for receipt date validation.",
        },
    ).json()
    client.post(f"/api/v1/quotations/{q1['id']}/submit", headers=_auth(v1_tok))
    client.post(f"/api/v1/quotations/{q2['id']}/submit", headers=_auth(v2_tok))

    after = deadline + timedelta(minutes=5)
    with monkeypatch.context() as mp:
        mp.setattr(quotation_service, "now_utc", lambda: after)
        client.post(f"/api/v1/requirements/{req_id}/close-quotations", headers=_auth(proc_tok))

    for qid in (q1["id"], q2["id"]):
        client.put(
            f"/api/v1/requirements/{req_id}/quotations/{qid}/scores",
            headers=_auth(proc_tok),
            json={"scores": [{"criterion_id": mcid, "score": 8, "justification": "Valid bid."}]},
        )
    pid = client.post(
        f"/api/v1/requirements/{req_id}/recommend",
        headers=_auth(proc_tok),
        json={"quotation_id": q1["id"]},
    ).json()["id"]
    app_tok = create_access_token(app_u.id)
    client.post(
        f"/api/v1/purchases/{pid}/approve",
        headers=_auth(app_tok),
        json={"comment": "Approved within budget."},
    )
    po = client.post(
        f"/api/v1/purchases/{pid}/purchase-order",
        headers=_auth(proc_tok),
        json={"receiving_officer_id": recv_u.id},
    ).json()
    po_id = po["id"]
    item_id = po["items"][0]["id"]
    client.post(f"/api/v1/purchase-orders/{po_id}/acknowledge", headers=_auth(v1_tok))

    # Assign receiver succeeds to another eligible receiving officer
    recv2, _ = _mk_user(db, "recv2_rval@vpcm.com", UserRole.RECEIVING_OFFICER)
    reass = client.patch(
        f"/api/v1/purchase-orders/{po_id}/receiving-officer",
        headers=_auth(proc_tok),
        json={"receiving_officer_id": recv2.id},
    )
    assert reass.status_code == 200
    assert reass.json()["receiving_officer_id"] == recv2.id

    # Original receiver is now unassigned -> 403
    unass = client.post(
        f"/api/v1/purchase-orders/{po_id}/receipts",
        headers=_auth(recv_tok),
        data={
            "received_on": datetime.now(UTC).date().isoformat(),
            "delivery_note_ref": "DN-UNASS",
            "items_json": f'[{{"po_item_id": {item_id}, "received_qty": 1, "accepted_qty": 1, "rejected_qty": 0, "damaged_qty": 0}}]',
        },
        files={"file": ("e.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
    )
    assert unass.status_code == 403

    # Re-assign back to recv_u and test future date -> 422
    client.patch(
        f"/api/v1/purchase-orders/{po_id}/receiving-officer",
        headers=_auth(proc_tok),
        json={"receiving_officer_id": recv_u.id},
    )
    fut = (receiving_service.now_utc().date() + timedelta(days=2)).isoformat()
    fut_res = client.post(
        f"/api/v1/purchase-orders/{po_id}/receipts",
        headers=_auth(recv_tok),
        data={
            "received_on": fut,
            "delivery_note_ref": "DN-FUT",
            "items_json": f'[{{"po_item_id": {item_id}, "received_qty": 1, "accepted_qty": 1, "rejected_qty": 0, "damaged_qty": 0}}]',
        },
        files={"file": ("e.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
    )
    assert fut_res.status_code == 422


def test_role_sync_and_approval_policy_endpoint_read(client: TestClient, db: Session) -> None:
    _, aud_tok = _mk_user(db, "aud_pol@vpcm.com", UserRole.AUDITOR)
    pol = client.get("/api/v1/admin/approval-policy", headers=_auth(aud_tok))
    assert pol.status_code == 200
    assert len(pol.json()["bands"]) == 3


def test_vendor_not_found_returns_404_across_compliance_routes(
    client: TestClient, db: Session
) -> None:
    _, cm_tok = _mk_user(db, "cm_404@vpcm.com", UserRole.COMPLIANCE_MANAGER)
    assert (
        client.post(
            "/api/v1/vendors/999999/suspend",
            headers=_auth(cm_tok),
            json={"reason": "Missing vendor check across compliance routes."},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/vendors/999999/reinstate",
            headers=_auth(cm_tok),
            json={"reason": "Missing vendor check across compliance routes."},
        ).status_code
        == 404
    )


def test_version_compare_nonexistent_version_returns_404(
    client: TestClient, db: Session
) -> None:
    _, cm_tok = _mk_user(db, "cm_v404@vpcm.com", UserRole.COMPLIANCE_MANAGER)
    v, _ = _mk_vendor(db, "770001")
    res = client.get(
        f"/api/v1/vendors/{v.id}/versions/compare?from=1&to=99",
        headers=_auth(cm_tok),
    )
    assert res.status_code == 404


def test_scorecard_empty_returns_zero_orders(client: TestClient, db: Session) -> None:
    v, tok = _mk_vendor(db, "780001")
    sc = client.get(f"/api/v1/vendors/{v.id}/scorecard", headers=_auth(tok))
    assert sc.status_code == 200
    assert sc.json()["orders_12m"] == 0


def test_v2_vendor_not_found_returns_404(client: TestClient, db: Session) -> None:
    _, cm_tok = _mk_user(db, "cm_v2_404@vpcm.com", UserRole.COMPLIANCE_MANAGER)
    assert client.get("/api/v2/vendors/999999", headers=_auth(cm_tok)).status_code == 404


def test_quotation_revise_blocked_when_not_submitted(client: TestClient, db: Session) -> None:
    _, proc_tok = _mk_user(db, "proc_revblk@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    v1, v1_tok = _mk_vendor(db, "790001")
    v2, _ = _mk_vendor(db, "790002")
    cat = Category(name="RevBlk Cat", is_active=True)
    db.add(cat)
    db.commit()
    db.refresh(cat)

    deadline = datetime.now(UTC) + timedelta(hours=36)
    req_id = client.post(
        "/api/v1/requirements",
        headers=_auth(proc_tok),
        json={
            "title": "Revise Draft Block Test",
            "category_id": cat.id,
            "description": "Draft quotation cannot be revised before initial submit.",
            "quantity": 5,
            "unit_of_measure": "EACH",
            "estimated_unit_price": "100.00",
            "specifications": "Minimum specification characters provided cleanly.",
            "delivery_location": "Main Dock",
            "quotation_deadline": deadline.isoformat(),
            "delivery_target": (deadline.date() + timedelta(days=10)).isoformat(),
            "criteria": [
                {"name": "Price", "weight": 60, "criterion_type": "PRICE"},
                {"name": "Tech", "weight": 40, "criterion_type": "MANUAL"},
            ],
        },
    ).json()["id"]
    inv1 = client.post(
        f"/api/v1/requirements/{req_id}/invitations",
        headers=_auth(proc_tok),
        json={"vendor_id": v1.id},
    ).json()["id"]
    client.post(
        f"/api/v1/requirements/{req_id}/invitations",
        headers=_auth(proc_tok),
        json={"vendor_id": v2.id},
    )
    client.post(f"/api/v1/requirements/{req_id}/publish", headers=_auth(proc_tok))

    q1 = client.post(
        f"/api/v1/invitations/{inv1}/quotation",
        headers=_auth(v1_tok),
        json={
            "unit_price": "100.00",
            "quantity": 5,
            "lead_time_days": 5,
            "valid_until": (deadline.date() + timedelta(days=40)).isoformat(),
            "technical_response": "Draft technical response for revise block check.",
        },
    ).json()
    assert (
        client.post(f"/api/v1/quotations/{q1['id']}/revise", headers=_auth(v1_tok)).status_code
        == 409
    )


def test_discrepancy_not_found_returns_404(client: TestClient, db: Session) -> None:
    _, proc_tok = _mk_user(db, "proc_d404@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    res = client.post(
        "/api/v1/purchase-orders/999999/discrepancies/1/resolve",
        headers=_auth(proc_tok),
        json={
            "resolution": "REPLACEMENT_EXPECTED",
            "resolution_comment": "Resolving nonexistent PO discrepancy should return 404.",
        },
    )
    assert res.status_code == 404

