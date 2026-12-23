from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.dbmodel.enums import UserRole, VendorStatus
from app.dbmodel.models import AuditLog, Category, Purchase, PurchaseApproval, User, Vendor
from app.services import purchase_service, quotation_service


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_user(
    db: Session,
    email: str,
    role: UserRole,
    *,
    vendor_id: int | None = None,
    approval_limit: Decimal | None = None,
) -> tuple[User, str]:
    user = User(
        email=email,
        password_hash=hash_password("Password123!"),
        full_name=email.split("@")[0],
        role=role.value,
        vendor_id=vendor_id,
        approval_limit=approval_limit,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user, create_access_token(user.id)


def _create_vendor(db: Session, suffix: str) -> tuple[Vendor, str]:
    vendor = Vendor(
        legal_name=f"Vendor {suffix} Ltd",
        registration_number=f"RC-{suffix}",
        tax_id=f"TX100{suffix}",
        status=VendorStatus.APPROVED.value,
        version=1,
    )
    db.add(vendor)
    db.flush()
    _, token = _create_user(db, f"v{suffix}@vendor.com", UserRole.VENDOR, vendor_id=vendor.id)
    return vendor, token


def _setup_under_evaluation(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    *,
    unit_price_1: str = "100.00",
    unit_price_2: str = "200.00",
    quantity: int = 10,
) -> dict:
    _, proc_token = _create_user(db, "proc@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    cat = Category(name="Hardware", is_active=True)
    db.add(cat)
    db.commit()
    db.refresh(cat)

    v1, v1_token = _create_vendor(db, "400001")
    v2, v2_token = _create_vendor(db, "400002")

    deadline = datetime.now(timezone.utc) + timedelta(hours=48)
    req_res = client.post(
        "/api/v1/requirements",
        headers=_headers(proc_token),
        json={
            "title": "Enterprise Hardware Purchase",
            "category_id": cat.id,
            "description": "Procurement of enterprise hardware units for HQ deployment.",
            "quantity": quantity,
            "unit_of_measure": "EACH",
            "estimated_unit_price": unit_price_1,
            "specifications": "Enterprise grade with 3-year next business day support.",
            "delivery_location": "HQ Central Dock",
            "quotation_deadline": deadline.isoformat(),
            "delivery_target": (deadline.date() + timedelta(days=10)).isoformat(),
            "criteria": [
                {"name": "Price", "weight": 60, "criterion_type": "PRICE"},
                {"name": "Quality", "weight": 40, "criterion_type": "MANUAL"},
            ],
        },
    )
    assert req_res.status_code == 201, req_res.text
    req_id = req_res.json()["id"]
    manual_criterion_id = next(
        c["id"] for c in req_res.json()["criteria"] if c["criterion_type"] == "MANUAL"
    )

    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/invitations",
            headers=_headers(proc_token),
            json={"vendor_id": v1.id},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/invitations",
            headers=_headers(proc_token),
            json={"vendor_id": v2.id},
        ).status_code
        == 201
    )
    assert (
        client.post(f"/api/v1/requirements/{req_id}/publish", headers=_headers(proc_token)).status_code
        == 200
    )

    inv1_id = client.get("/api/v1/invitations", headers=_headers(v1_token)).json()[0]["invitation_id"]
    inv2_id = client.get("/api/v1/invitations", headers=_headers(v2_token)).json()[0]["invitation_id"]

    q1_id = client.post(
        f"/api/v1/invitations/{inv1_id}/quotation",
        headers=_headers(v1_token),
        json={
            "unit_price": unit_price_1,
            "quantity": quantity,
            "lead_time_days": 10,
            "valid_until": (deadline.date() + timedelta(days=35)).isoformat(),
            "technical_response": "Vendor 1 complete technical specification and delivery plan.",
        },
    ).json()["id"]
    assert client.post(f"/api/v1/quotations/{q1_id}/submit", headers=_headers(v1_token)).status_code == 200

    q2_id = client.post(
        f"/api/v1/invitations/{inv2_id}/quotation",
        headers=_headers(v2_token),
        json={
            "unit_price": unit_price_2,
            "quantity": quantity,
            "lead_time_days": 7,
            "valid_until": (deadline.date() + timedelta(days=35)).isoformat(),
            "technical_response": "Vendor 2 complete technical specification and delivery plan.",
        },
    ).json()["id"]
    assert client.post(f"/api/v1/quotations/{q2_id}/submit", headers=_headers(v2_token)).status_code == 200

    after_deadline = deadline + timedelta(minutes=5)
    monkeypatch.setattr(quotation_service, "now_utc", lambda: after_deadline)
    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/close-quotations", headers=_headers(proc_token)
        ).status_code
        == 200
    )

    return {
        "req_id": req_id,
        "proc_token": proc_token,
        "v1_token": v1_token,
        "v2_token": v2_token,
        "q1_id": q1_id,
        "q2_id": q2_id,
        "manual_criterion_id": manual_criterion_id,
    }


def test_price_score_and_weighted_total_exact_decimal(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_under_evaluation(client, db, monkeypatch, unit_price_1="100.00", unit_price_2="200.00", quantity=10)

    # Q1: price_score = 10 * 1000 / 1000 = 10.00; manual = 8 -> (10/10)*60 + (8/10)*40 = 92.00
    s1 = client.put(
        f"/api/v1/requirements/{ctx['req_id']}/quotations/{ctx['q1_id']}/scores",
        headers=_headers(ctx["proc_token"]),
        json={
            "scores": [
                {
                    "criterion_id": ctx["manual_criterion_id"],
                    "score": 8,
                    "justification": "Solid technical response and standard warranty.",
                }
            ]
        },
    )
    assert s1.status_code == 200, s1.text
    assert Decimal(s1.json()["price_score"]) == Decimal("10.00")
    assert Decimal(s1.json()["weighted_total"]) == Decimal("92.00")

    # Q2: price_score = 10 * 1000 / 2000 = 5.00; manual = 10 -> (5/10)*60 + (10/10)*40 = 70.00
    s2 = client.put(
        f"/api/v1/requirements/{ctx['req_id']}/quotations/{ctx['q2_id']}/scores",
        headers=_headers(ctx["proc_token"]),
        json={
            "scores": [
                {
                    "criterion_id": ctx["manual_criterion_id"],
                    "score": 10,
                    "justification": "Exceptional quality and fastest delivery schedule.",
                }
            ]
        },
    )
    assert s2.status_code == 200
    assert Decimal(s2.json()["price_score"]) == Decimal("5.00")
    assert Decimal(s2.json()["weighted_total"]) == Decimal("70.00")


def test_recommend_when_not_all_quotations_scored_returns_409(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_under_evaluation(client, db, monkeypatch)

    # Score only Q1, leave Q2 unscored
    assert (
        client.put(
            f"/api/v1/requirements/{ctx['req_id']}/quotations/{ctx['q1_id']}/scores",
            headers=_headers(ctx["proc_token"]),
            json={
                "scores": [
                    {
                        "criterion_id": ctx["manual_criterion_id"],
                        "score": 8,
                        "justification": "Adequate technical proposal and SLA.",
                    }
                ]
            },
        ).status_code
        == 200
    )

    rec = client.post(
        f"/api/v1/requirements/{ctx['req_id']}/recommend",
        headers=_headers(ctx["proc_token"]),
        json={"quotation_id": ctx["q1_id"]},
    )
    assert rec.status_code == 409
    assert rec.json()["error"]["code"] == "INVALID_TRANSITION"


def test_recommend_non_top_without_reason_returns_422_and_with_reason_succeeds(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_under_evaluation(client, db, monkeypatch)

    for qid, score in ((ctx["q1_id"], 8), (ctx["q2_id"], 10)):
        assert (
            client.put(
                f"/api/v1/requirements/{ctx['req_id']}/quotations/{qid}/scores",
                headers=_headers(ctx["proc_token"]),
                json={
                    "scores": [
                        {
                            "criterion_id": ctx["manual_criterion_id"],
                            "score": score,
                            "justification": "Evaluated according to published requirement criteria.",
                        }
                    ]
                },
            ).status_code
            == 200
        )

    # Q2 has lower weighted total (70 vs 92): missing reason -> 422
    no_reason = client.post(
        f"/api/v1/requirements/{ctx['req_id']}/recommend",
        headers=_headers(ctx["proc_token"]),
        json={"quotation_id": ctx["q2_id"]},
    )
    assert no_reason.status_code == 422

    # With reason (30+ chars) -> 201
    with_reason = client.post(
        f"/api/v1/requirements/{ctx['req_id']}/recommend",
        headers=_headers(ctx["proc_token"]),
        json={
            "quotation_id": ctx["q2_id"],
            "recommendation_reason": "Vendor 2 guarantees urgent delivery within 7 days for critical project launch.",
        },
    )
    assert with_reason.status_code == 201
    assert with_reason.json()["status"] == "PENDING_APPROVAL"


def test_vendor_calling_approve_returns_403_and_no_row_created(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_under_evaluation(client, db, monkeypatch)
    for qid in (ctx["q1_id"], ctx["q2_id"]):
        client.put(
            f"/api/v1/requirements/{ctx['req_id']}/quotations/{qid}/scores",
            headers=_headers(ctx["proc_token"]),
            json={
                "scores": [
                    {
                        "criterion_id": ctx["manual_criterion_id"],
                        "score": 8,
                        "justification": "Meets baseline technical requirements.",
                    }
                ]
            },
        )
    purchase_id = client.post(
        f"/api/v1/requirements/{ctx['req_id']}/recommend",
        headers=_headers(ctx["proc_token"]),
        json={"quotation_id": ctx["q1_id"]},
    ).json()["id"]

    res = client.post(
        f"/api/v1/purchases/{purchase_id}/approve",
        headers=_headers(ctx["v1_token"]),
        json={"comment": "Attempting unauthorized approval as vendor."},
    )
    assert res.status_code == 403
    assert db.scalar(select(func.count()).select_from(PurchaseApproval)) == 0
    denied_log = db.scalar(
        select(AuditLog).where(AuditLog.action == "PERMISSION_DENIED")
    )
    assert denied_log is not None
    assert denied_log.details["role"] == UserRole.VENDOR.value


def test_large_purchase_limit_two_approvers_duplicate_and_po_issuance(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 30,000 * 10 = 300,000 -> requires 2 different approvers
    ctx = _setup_under_evaluation(
        client, db, monkeypatch, unit_price_1="30000.00", unit_price_2="35000.00", quantity=10
    )
    for qid in (ctx["q1_id"], ctx["q2_id"]):
        client.put(
            f"/api/v1/requirements/{ctx['req_id']}/quotations/{qid}/scores",
            headers=_headers(ctx["proc_token"]),
            json={
                "scores": [
                    {
                        "criterion_id": ctx["manual_criterion_id"],
                        "score": 9,
                        "justification": "Strong technical compliance and support terms.",
                    }
                ]
            },
        )

    purchase = client.post(
        f"/api/v1/requirements/{ctx['req_id']}/recommend",
        headers=_headers(ctx["proc_token"]),
        json={"quotation_id": ctx["q1_id"]},
    ).json()
    assert Decimal(purchase["amount"]) == Decimal("300000.00")
    assert purchase["required_approvals"] == 2
    pid = purchase["id"]

    _, app_low = _create_user(db, "low@vpcm.com", UserRole.APPROVER, approval_limit=Decimal("50000.00"))
    _, app_high1 = _create_user(db, "high1@vpcm.com", UserRole.APPROVER, approval_limit=Decimal("500000.00"))
    _, app_high2 = _create_user(db, "high2@vpcm.com", UserRole.APPROVER, approval_limit=Decimal("1000000.00"))

    # Low limit approver -> 403 LIMIT_EXCEEDED
    too_low = client.post(
        f"/api/v1/purchases/{pid}/approve",
        headers=_headers(app_low),
        json={"comment": "Approving purchase within my normal check."},
    )
    assert too_low.status_code == 403
    assert too_low.json()["error"]["code"] == "LIMIT_EXCEEDED"

    # First high-limit approver -> still PENDING_APPROVAL (1 of 2)
    a1 = client.post(
        f"/api/v1/purchases/{pid}/approve",
        headers=_headers(app_high1),
        json={"comment": "First approval confirmed for budget allocation."},
    )
    assert a1.status_code == 200
    assert a1.json()["status"] == "PENDING_APPROVAL"
    assert a1.json()["approvals_received"] == 1

    # Same approver twice -> 409 DUPLICATE_APPROVAL
    dup = client.post(
        f"/api/v1/purchases/{pid}/approve",
        headers=_headers(app_high1),
        json={"comment": "Trying to approve a second time myself."},
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "DUPLICATE_APPROVAL"

    # Cannot issue PO while still PENDING_APPROVAL -> 409
    assert (
        client.post(
            f"/api/v1/purchases/{pid}/purchase-order",
            headers=_headers(ctx["proc_token"]),
            json={},
        ).status_code
        == 409
    )

    # Second different approver -> APPROVED
    a2 = client.post(
        f"/api/v1/purchases/{pid}/approve",
        headers=_headers(app_high2),
        json={"comment": "Second finance approval granted for release."},
    )
    assert a2.status_code == 200
    assert a2.json()["status"] == "APPROVED"

    # Sending unit_price in PO body -> 422
    bad_po = client.post(
        f"/api/v1/purchases/{pid}/purchase-order",
        headers=_headers(ctx["proc_token"]),
        json={"unit_price": "1.00"},
    )
    assert bad_po.status_code == 422

    # Issue PO cleanly
    po = client.post(
        f"/api/v1/purchases/{pid}/purchase-order",
        headers=_headers(ctx["proc_token"]),
        json={"notes": "Deliver to receiving bay 2."},
    )
    assert po.status_code == 201, po.text
    po_body = po.json()
    assert po_body["po_number"].startswith("PO-")
    assert Decimal(po_body["unit_price"]) == Decimal("30000.00")
    assert po_body["quantity"] == 10
    assert Decimal(po_body["total_amount"]) == Decimal("300000.00")

    # Issuing twice -> 409
    assert (
        client.post(
            f"/api/v1/purchases/{pid}/purchase-order",
            headers=_headers(ctx["proc_token"]),
            json={},
        ).status_code
        == 409
    )

    # Vendor 1 can view own PO; Vendor 2 gets 404
    assert client.get(f"/api/v1/purchase-orders/{po_body['id']}", headers=_headers(ctx["v1_token"])).status_code == 200
    assert client.get(f"/api/v1/purchase-orders/{po_body['id']}", headers=_headers(ctx["v2_token"])).status_code == 404


def test_rejection_returns_requirement_and_blocks_re_recommend(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_under_evaluation(client, db, monkeypatch)
    for qid in (ctx["q1_id"], ctx["q2_id"]):
        client.put(
            f"/api/v1/requirements/{ctx['req_id']}/quotations/{qid}/scores",
            headers=_headers(ctx["proc_token"]),
            json={
                "scores": [
                    {
                        "criterion_id": ctx["manual_criterion_id"],
                        "score": 8,
                        "justification": "Meets technical requirements.",
                    }
                ]
            },
        )
    pid = client.post(
        f"/api/v1/requirements/{ctx['req_id']}/recommend",
        headers=_headers(ctx["proc_token"]),
        json={"quotation_id": ctx["q1_id"]},
    ).json()["id"]

    _, app_token = _create_user(db, "approver@vpcm.com", UserRole.APPROVER, approval_limit=Decimal("50000.00"))
    rej = client.post(
        f"/api/v1/purchases/{pid}/reject",
        headers=_headers(app_token),
        json={"comment": "Rejected due to warranty exclusions on vendor 1."},
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "REJECTED"

    # Requirement back to UNDER_EVALUATION; PO cannot be issued
    req_detail = client.get(f"/api/v1/requirements/{ctx['req_id']}", headers=_headers(ctx["proc_token"])).json()
    assert req_detail["status"] == "UNDER_EVALUATION"
    assert (
        client.post(
            f"/api/v1/purchases/{pid}/purchase-order",
            headers=_headers(ctx["proc_token"]),
            json={},
        ).status_code
        == 409
    )

    # Re-recommending rejected Q1 -> 409; recommending Q2 -> 201
    assert (
        client.post(
            f"/api/v1/requirements/{ctx['req_id']}/recommend",
            headers=_headers(ctx["proc_token"]),
            json={"quotation_id": ctx["q1_id"]},
        ).status_code
        == 409
    )
    rec2 = client.post(
        f"/api/v1/requirements/{ctx['req_id']}/recommend",
        headers=_headers(ctx["proc_token"]),
        json={"quotation_id": ctx["q2_id"]},
    )
    assert rec2.status_code == 201


def test_self_approval_blocked_with_403(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_under_evaluation(client, db, monkeypatch)
    for qid in (ctx["q1_id"], ctx["q2_id"]):
        client.put(
            f"/api/v1/requirements/{ctx['req_id']}/quotations/{qid}/scores",
            headers=_headers(ctx["proc_token"]),
            json={
                "scores": [
                    {
                        "criterion_id": ctx["manual_criterion_id"],
                        "score": 8,
                        "justification": "Meets technical requirements.",
                    }
                ]
            },
        )
    purchase = client.post(
        f"/api/v1/requirements/{ctx['req_id']}/recommend",
        headers=_headers(ctx["proc_token"]),
        json={"quotation_id": ctx["q1_id"]},
    ).json()

    # Fixture: temporarily grant APPROVER role & limit to the same user who recommended
    recommender = db.get(User, purchase["recommended_by"])
    assert recommender is not None
    recommender.role = UserRole.APPROVER.value
    recommender.approval_limit = Decimal("500000.00")
    db.commit()

    res = client.post(
        f"/api/v1/purchases/{purchase['id']}/approve",
        headers=_headers(ctx["proc_token"]),
        json={"comment": "Attempting to self-approve my own recommendation."},
    )
    assert res.status_code == 403


def test_failed_action_leaves_no_partial_rows(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_under_evaluation(client, db, monkeypatch)
    for qid in (ctx["q1_id"], ctx["q2_id"]):
        client.put(
            f"/api/v1/requirements/{ctx['req_id']}/quotations/{qid}/scores",
            headers=_headers(ctx["proc_token"]),
            json={
                "scores": [
                    {
                        "criterion_id": ctx["manual_criterion_id"],
                        "score": 8,
                        "justification": "Meets technical requirements.",
                    }
                ]
            },
        )
    pid = client.post(
        f"/api/v1/requirements/{ctx['req_id']}/recommend",
        headers=_headers(ctx["proc_token"]),
        json={"quotation_id": ctx["q1_id"]},
    ).json()["id"]

    _, app_token = _create_user(db, "rollback_app@vpcm.com", UserRole.APPROVER, approval_limit=Decimal("50000.00"))

    # Force a crash right after PurchaseApproval is flushed and Purchase/Requirement status changed
    def boom(*args, **kwargs):
        raise RuntimeError("Simulated database failure mid-transaction")

    monkeypatch.setattr(purchase_service, "AuditLog", boom)

    with pytest.raises(RuntimeError):
        client.post(
            f"/api/v1/purchases/{pid}/approve",
            headers=_headers(app_token),
            json={"comment": "Should roll back cleanly if audit insert crashes."},
        )

    db.expire_all()
    purchase_row = db.get(Purchase, pid)
    assert purchase_row is not None
    assert purchase_row.status == "PENDING_APPROVAL"
    assert db.scalar(select(func.count()).select_from(PurchaseApproval)) == 0


def test_admin_audit_logs_user_management_and_dashboard(
    client: TestClient, db: Session
) -> None:
    _, proc_token = _create_user(db, "proc_dash@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    _, admin_token = _create_user(db, "admin@vpcm.com", UserRole.ADMIN)
    _, auditor_token = _create_user(db, "auditor@vpcm.com", UserRole.AUDITOR)

    # Non-auditor (including Admin per P2-2) calling /audit-logs -> 403
    assert client.get("/api/v1/audit-logs", headers=_headers(proc_token)).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=_headers(admin_token)).status_code == 403

    # Admin creates an approver and updates limit & active status
    created = client.post(
        "/api/v1/admin/users",
        headers=_headers(admin_token),
        json={
            "email": "newapprover@vpcm.com",
            "password": "StrongPassword123!",
            "full_name": "New Approver",
            "role": "APPROVER",
            "approval_limit": "75000.00",
        },
    )
    assert created.status_code == 201
    uid = created.json()["id"]

    patched = client.patch(
        f"/api/v1/admin/users/{uid}",
        headers=_headers(admin_token),
        json={"approval_limit": "150000.00", "is_active": False},
    )
    assert patched.status_code == 200
    assert Decimal(patched.json()["approval_limit"]) == Decimal("150000.00")
    assert patched.json()["is_active"] is False

    role_changed = client.patch(
        f"/api/v1/admin/users/{uid}",
        headers=_headers(admin_token),
        json={"role": "PROCUREMENT_OFFICER"},
    )
    assert role_changed.status_code == 200
    assert role_changed.json()["role"] == "PROCUREMENT_OFFICER"
    assert role_changed.json()["approval_limit"] is None

    admin_id = db.scalar(select(User.id).where(User.email == "admin@vpcm.com"))
    self_role = client.patch(
        f"/api/v1/admin/users/{admin_id}",
        headers=_headers(admin_token),
        json={"role": "VENDOR"},
    )
    assert self_role.status_code == 403

    logs = client.get(
        "/api/v1/audit-logs?action=APPROVAL_LIMIT_CHANGED",
        headers=_headers(auditor_token),
    )
    assert logs.status_code == 200
    assert logs.json()["total"] >= 1

    dash = client.get("/api/v1/dashboard", headers=_headers(admin_token))
    assert dash.status_code == 200
    assert dash.json()["role"] == "ADMIN"
    assert "total_users" in dash.json()["counts"]


def test_approver_only_sees_pending_purchases_within_limit(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_under_evaluation(
        client, db, monkeypatch, unit_price_1="15000.00", unit_price_2="20000.00", quantity=10
    )
    for qid in (ctx["q1_id"], ctx["q2_id"]):
        client.put(
            f"/api/v1/requirements/{ctx['req_id']}/quotations/{qid}/scores",
            headers=_headers(ctx["proc_token"]),
            json={
                "scores": [
                    {
                        "criterion_id": ctx["manual_criterion_id"],
                        "score": 8,
                        "justification": "Meets technical specification requirements.",
                    }
                ]
            },
        )
    client.post(
        f"/api/v1/requirements/{ctx['req_id']}/recommend",
        headers=_headers(ctx["proc_token"]),
        json={"quotation_id": ctx["q1_id"]},
    )

    _, app_50k = _create_user(db, "a50k@vpcm.com", UserRole.APPROVER, approval_limit=Decimal("50000.00"))
    _, app_200k = _create_user(db, "a200k@vpcm.com", UserRole.APPROVER, approval_limit=Decimal("200000.00"))

    assert client.get("/api/v1/purchases", headers=_headers(app_50k)).json()["total"] == 0
    assert client.get("/api/v1/purchases", headers=_headers(app_200k)).json()["total"] == 1


def test_non_admin_cannot_create_category_or_manage_users(
    client: TestClient, db: Session
) -> None:
    _, proc_token = _create_user(db, "proc_cat@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    assert (
        client.post(
            "/api/v1/categories",
            headers=_headers(proc_token),
            json={"name": "Unauthorized Category"},
        ).status_code
        == 403
    )
    assert client.get("/api/v1/admin/users", headers=_headers(proc_token)).status_code == 403


def test_role_dashboards_return_counts_for_all_roles(
    client: TestClient, db: Session
) -> None:
    _, ver_token = _create_user(db, "ver_d@vpcm.com", UserRole.VERIFICATION_OFFICER)
    _, proc_token = _create_user(db, "proc_d@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    _, app_token = _create_user(db, "app_d@vpcm.com", UserRole.APPROVER, approval_limit=Decimal("50000.00"))

    assert client.get("/api/v1/dashboard", headers=_headers(ver_token)).json()["role"] == "VERIFICATION_OFFICER"
    assert client.get("/api/v1/dashboard", headers=_headers(proc_token)).json()["role"] == "PROCUREMENT_OFFICER"
    assert client.get("/api/v1/dashboard", headers=_headers(app_token)).json()["role"] == "APPROVER"
