from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.dbmodel.enums import UserRole, VendorStatus
from app.dbmodel.models import Category, User, Vendor
from app.services import quotation_service, requirement_service


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_user(db: Session, email: str, role: UserRole, vendor_id: int | None = None) -> tuple[User, str]:
    user = User(
        email=email,
        password_hash=hash_password("Password123!"),
        full_name=email.split("@")[0],
        role=role.value,
        vendor_id=vendor_id,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user, create_access_token(user.id)


def _create_vendor_with_user(db: Session, suffix: str, status: VendorStatus) -> tuple[Vendor, str]:
    vendor = Vendor(
        legal_name=f"Vendor {suffix} Ltd",
        registration_number=f"RC-{suffix}" if status == VendorStatus.APPROVED else None,
        tax_id=f"TX100{suffix}" if status == VendorStatus.APPROVED else None,
        status=status.value,
        version=1,
    )
    db.add(vendor)
    db.flush()
    _, token = _create_user(db, f"v{suffix}@vendor.com", UserRole.VENDOR, vendor_id=vendor.id)
    return vendor, token


def _create_category(db: Session, name: str, is_active: bool = True) -> Category:
    cat = Category(name=name, is_active=is_active)
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return cat


def _full_req_payload(category_id: int, deadline: datetime) -> dict:
    return {
        "title": "Laptops Procurement Batch 2026",
        "category_id": category_id,
        "description": "Fifty business laptops with 16GB RAM and 512GB SSD storage.",
        "quantity": 50,
        "unit_of_measure": "EACH",
        "estimated_unit_price": "1200.00",
        "specifications": "14-inch IPS display, Intel i5/Ryzen 5, 3-year onsite warranty.",
        "delivery_location": "HQ Warehouse Building A",
        "quotation_deadline": deadline.isoformat(),
        "delivery_target": (deadline.date() + timedelta(days=10)).isoformat(),
        "criteria": [
            {"name": "Price", "weight": 60, "criterion_type": "PRICE"},
            {"name": "Delivery & Support", "weight": 40, "criterion_type": "MANUAL"},
        ],
    }


def _setup_published_requirement(
    client: TestClient, db: Session
) -> tuple[int, str, Vendor, str, Vendor, str, datetime]:
    _, proc_token = _create_user(db, "proc@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    cat = _create_category(db, "IT Equipment", is_active=True)
    v1, v1_token = _create_vendor_with_user(db, "100001", VendorStatus.APPROVED)
    v2, v2_token = _create_vendor_with_user(db, "100002", VendorStatus.APPROVED)

    deadline = datetime.now(timezone.utc) + timedelta(hours=48)
    req_res = client.post(
        "/api/v1/requirements",
        headers=_headers(proc_token),
        json=_full_req_payload(cat.id, deadline),
    )
    assert req_res.status_code == 201, req_res.text
    req_id = req_res.json()["id"]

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
    pub = client.post(
        f"/api/v1/requirements/{req_id}/publish", headers=_headers(proc_token)
    )
    assert pub.status_code == 200, pub.text
    assert pub.json()["status"] == "PUBLISHED"
    return req_id, proc_token, v1, v1_token, v2, v2_token, deadline


def test_criteria_weights_must_sum_to_100(client: TestClient, db: Session) -> None:
    _, proc_token = _create_user(db, "proc1@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    cat = _create_category(db, "Hardware", is_active=True)
    deadline = datetime.now(timezone.utc) + timedelta(hours=48)

    for bad_weights in ([50, 49], [60, 41]):
        payload = _full_req_payload(cat.id, deadline)
        payload["criteria"][0]["weight"] = bad_weights[0]
        payload["criteria"][1]["weight"] = bad_weights[1]
        res = client.post("/api/v1/requirements", headers=_headers(proc_token), json=payload)
        assert res.status_code == 422

    ok = client.post(
        "/api/v1/requirements",
        headers=_headers(proc_token),
        json=_full_req_payload(cat.id, deadline),
    )
    assert ok.status_code == 201


def test_zero_or_two_price_criteria_returns_422(client: TestClient, db: Session) -> None:
    _, proc_token = _create_user(db, "proc2@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    cat = _create_category(db, "Software", is_active=True)
    deadline = datetime.now(timezone.utc) + timedelta(hours=48)

    no_price = _full_req_payload(cat.id, deadline)
    no_price["criteria"] = [
        {"name": "Quality", "weight": 50, "criterion_type": "MANUAL"},
        {"name": "Delivery", "weight": 50, "criterion_type": "MANUAL"},
    ]
    assert client.post("/api/v1/requirements", headers=_headers(proc_token), json=no_price).status_code == 422

    two_price = _full_req_payload(cat.id, deadline)
    two_price["criteria"] = [
        {"name": "Base Price", "weight": 50, "criterion_type": "PRICE"},
        {"name": "Support Price", "weight": 50, "criterion_type": "PRICE"},
    ]
    assert client.post("/api/v1/requirements", headers=_headers(proc_token), json=two_price).status_code == 422


def test_inactive_category_returns_422(client: TestClient, db: Session) -> None:
    _, proc_token = _create_user(db, "proc3@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    inactive_cat = _create_category(db, "Old Category", is_active=False)
    res = client.post(
        "/api/v1/requirements",
        headers=_headers(proc_token),
        json={"title": "Office Chairs Requirement", "category_id": inactive_cat.id},
    )
    assert res.status_code == 422


def test_estimated_total_calculated_by_server_and_client_value_rejected(
    client: TestClient, db: Session
) -> None:
    _, proc_token = _create_user(db, "proc4@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    cat = _create_category(db, "Furniture", is_active=True)
    deadline = datetime.now(timezone.utc) + timedelta(hours=48)

    bad = _full_req_payload(cat.id, deadline)
    bad["estimated_total"] = "1.00"
    assert client.post("/api/v1/requirements", headers=_headers(proc_token), json=bad).status_code == 422

    good = _full_req_payload(cat.id, deadline)
    res = client.post("/api/v1/requirements", headers=_headers(proc_token), json=good)
    assert res.status_code == 201
    assert Decimal(res.json()["estimated_total"]) == Decimal("60000.00")


def test_publish_deadline_less_than_24_hours_returns_422(client: TestClient, db: Session) -> None:
    _, proc_token = _create_user(db, "proc5@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    cat = _create_category(db, "Networking", is_active=True)
    v1, _ = _create_vendor_with_user(db, "200001", VendorStatus.APPROVED)
    v2, _ = _create_vendor_with_user(db, "200002", VendorStatus.APPROVED)

    too_soon = datetime.now(timezone.utc) + timedelta(hours=12)
    req = client.post(
        "/api/v1/requirements",
        headers=_headers(proc_token),
        json=_full_req_payload(cat.id, too_soon),
    )
    req_id = req.json()["id"]
    client.post(f"/api/v1/requirements/{req_id}/invitations", headers=_headers(proc_token), json={"vendor_id": v1.id})
    client.post(f"/api/v1/requirements/{req_id}/invitations", headers=_headers(proc_token), json={"vendor_id": v2.id})

    pub = client.post(f"/api/v1/requirements/{req_id}/publish", headers=_headers(proc_token))
    assert pub.status_code == 422


def test_invite_draft_or_rejected_vendor_returns_422_and_duplicate_returns_409(
    client: TestClient, db: Session
) -> None:
    _, proc_token = _create_user(db, "proc6@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    cat = _create_category(db, "Monitors", is_active=True)
    draft_v, _ = _create_vendor_with_user(db, "300001", VendorStatus.DRAFT)
    rejected_v, _ = _create_vendor_with_user(db, "300002", VendorStatus.REJECTED)
    approved_v, _ = _create_vendor_with_user(db, "300003", VendorStatus.APPROVED)

    req_id = client.post(
        "/api/v1/requirements",
        headers=_headers(proc_token),
        json={"title": "Monitors Procurement Draft", "category_id": cat.id},
    ).json()["id"]

    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/invitations",
            headers=_headers(proc_token),
            json={"vendor_id": draft_v.id},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/invitations",
            headers=_headers(proc_token),
            json={"vendor_id": rejected_v.id},
        ).status_code
        == 422
    )

    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/invitations",
            headers=_headers(proc_token),
            json={"vendor_id": approved_v.id},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/invitations",
            headers=_headers(proc_token),
            json={"vendor_id": approved_v.id},
        ).status_code
        == 409
    )


def test_quotation_submit_sealed_rule_and_vendor_isolation(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    req_id, proc_token, _, v1_token, _, v2_token, deadline = _setup_published_requirement(
        client, db
    )

    # Vendor 1 sees own invitation
    inv1_list = client.get("/api/v1/invitations", headers=_headers(v1_token)).json()
    inv2_list = client.get("/api/v1/invitations", headers=_headers(v2_token)).json()
    assert len(inv1_list) == 1
    inv1_id = inv1_list[0]["invitation_id"]
    inv2_id = inv2_list[0]["invitation_id"]

    # Vendor 2 cannot create quotation for Vendor 1's invitation -> 404
    cross_inv = client.post(
        f"/api/v1/invitations/{inv1_id}/quotation",
        headers=_headers(v2_token),
        json={
            "unit_price": "1000.00",
            "quantity": 50,
            "lead_time_days": 14,
            "valid_until": (deadline.date() + timedelta(days=35)).isoformat(),
            "technical_response": "Comprehensive technical compliance response for 50 laptops.",
        },
    )
    assert cross_inv.status_code == 404

    # Vendor 1 creates and submits quotation before deadline
    q1 = client.post(
        f"/api/v1/invitations/{inv1_id}/quotation",
        headers=_headers(v1_token),
        json={
            "unit_price": "1100.00",
            "quantity": 50,
            "lead_time_days": 10,
            "valid_until": (deadline.date() + timedelta(days=35)).isoformat(),
            "technical_response": "Dell Latitude laptops with 3-year onsite support included.",
        },
    )
    assert q1.status_code == 201, q1.text
    q1_id = q1.json()["id"]
    assert Decimal(q1.json()["total_price"]) == Decimal("55000.00")

    sub1 = client.post(f"/api/v1/quotations/{q1_id}/submit", headers=_headers(v1_token))
    assert sub1.status_code == 200
    assert sub1.json()["status"] == "SUBMITTED"

    # Editing submitted quotation -> 409
    edit_after = client.patch(
        f"/api/v1/quotations/{q1_id}",
        headers=_headers(v1_token),
        json={"unit_price": "999.00"},
    )
    assert edit_after.status_code == 409

    # Vendor 2 cannot see Vendor 1's quotation -> 404
    assert client.get(f"/api/v1/quotations/{q1_id}", headers=_headers(v2_token)).status_code == 404

    # Officer sees ONLY sealed submission status (no prices!) before close
    sealed = client.get(
        f"/api/v1/requirements/{req_id}/quotations", headers=_headers(proc_token)
    )
    assert sealed.status_code == 200
    body = sealed.json()
    assert body["sealed"] is True
    assert body["quotations"] == []
    assert len(body["submissions"]) == 2
    assert any(s["submitted"] is True for s in body["submissions"])

    # Close before deadline -> 409
    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/close-quotations",
            headers=_headers(proc_token),
        ).status_code
        == 409
    )

    # Advance server clock past deadline
    after_deadline = deadline + timedelta(minutes=5)
    monkeypatch.setattr(quotation_service, "now_utc", lambda: after_deadline)
    monkeypatch.setattr(requirement_service, "now_utc", lambda: after_deadline)

    # Vendor 2 submitting after deadline -> 409 DEADLINE_PASSED
    late_q = client.post(
        f"/api/v1/invitations/{inv2_id}/quotation",
        headers=_headers(v2_token),
        json={
            "unit_price": "900.00",
            "quantity": 50,
            "lead_time_days": 12,
            "valid_until": (deadline.date() + timedelta(days=35)).isoformat(),
            "technical_response": "Late submission that must be blocked by the deadline.",
        },
    )
    assert late_q.status_code == 409
    assert late_q.json()["error"]["code"] == "DEADLINE_PASSED"

    # Now Officer closes quotations and sees full quotation
    closed = client.post(
        f"/api/v1/requirements/{req_id}/close-quotations", headers=_headers(proc_token)
    )
    assert closed.status_code == 200
    assert closed.json()["status"] == "UNDER_EVALUATION"

    unsealed = client.get(
        f"/api/v1/requirements/{req_id}/quotations", headers=_headers(proc_token)
    )
    assert unsealed.status_code == 200
    assert unsealed.json()["sealed"] is False
    assert len(unsealed.json()["quotations"]) == 1
    assert Decimal(unsealed.json()["quotations"][0]["total_price"]) == Decimal("55000.00")


def test_quotation_validation_and_close_with_no_quotations(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    req_id, proc_token, _, v1_token, _, _, deadline = _setup_published_requirement(client, db)
    inv1_id = client.get("/api/v1/invitations", headers=_headers(v1_token)).json()[0]["invitation_id"]

    # Wrong quantity, 0 price, negative price, 3 decimal places -> 422
    base_q = {
        "unit_price": "100.00",
        "quantity": 50,
        "lead_time_days": 10,
        "valid_until": (deadline.date() + timedelta(days=35)).isoformat(),
        "technical_response": "Valid length technical response text for testing rules.",
    }
    for bad_patch in (
        {"quantity": 49},
        {"unit_price": "0"},
        {"unit_price": "-10.00"},
        {"unit_price": "10.123"},
    ):
        bad = {**base_q, **bad_patch}
        res = client.post(
            f"/api/v1/invitations/{inv1_id}/quotation",
            headers=_headers(v1_token),
            json=bad,
        )
        assert res.status_code == 422

    # Advance past deadline with 0 submitted quotations -> 409 NO_QUOTATIONS
    after_deadline = deadline + timedelta(minutes=5)
    monkeypatch.setattr(quotation_service, "now_utc", lambda: after_deadline)
    close_empty = client.post(
        f"/api/v1/requirements/{req_id}/close-quotations", headers=_headers(proc_token)
    )
    assert close_empty.status_code == 409
    assert close_empty.json()["error"]["code"] == "NO_QUOTATIONS"
