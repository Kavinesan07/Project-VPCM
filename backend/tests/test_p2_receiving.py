from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.rbac import sync_user_roles
from app.core.security import create_access_token, hash_password
from app.dbmodel.enums import (
    DiscrepancyResolution,
    DiscrepancyType,
    PurchaseOrderStatus,
    UserRole,
    VendorMemberRole,
    VendorStatus,
)
from app.dbmodel.models import Category, PurchaseOrder, User, Vendor, VendorMember
from app.services import purchase_service, quotation_service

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
    approval_limit: Decimal | None = None,
) -> tuple[User, str]:
    u = User(
        email=email,
        password_hash=hash_password("StrongPass123!"),
        full_name=email.split("@")[0],
        role=role.value,
        vendor_id=vendor_id,
        approval_limit=approval_limit,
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


def _setup_issued_po(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    *,
    suffix: str = "500001",
    tolerance_pct: Decimal = Decimal("5.00"),
    ordered_qty: int = 20,
    unit_price: str = "100.00",
) -> dict:
    _, proc_tok = _mk_user(db, f"proc_{suffix}@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    _, app_tok = _mk_user(
        db,
        f"app_{suffix}@vpcm.com",
        UserRole.APPROVER,
        approval_limit=Decimal("500000.00"),
    )
    recv_user, recv_tok = _mk_user(db, f"recv_{suffix}@vpcm.com", UserRole.RECEIVING_OFFICER)

    cat = Category(
        name=f"Receiving Cat {suffix}",
        is_active=True,
        over_delivery_tolerance_pct=tolerance_pct,
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)

    v1 = Vendor(
        legal_name=f"Primary {suffix} Ltd",
        registration_number=f"RC-{suffix}",
        tax_id=f"TX200{suffix}",
        status=VendorStatus.ACTIVE.value,
        version=1,
    )
    v2 = Vendor(
        legal_name=f"Backup {suffix} Ltd",
        registration_number=f"RC-9{suffix[1:]}",
        tax_id=f"TX300{suffix}",
        status=VendorStatus.ACTIVE.value,
        version=1,
    )
    db.add_all([v1, v2])
    db.flush()
    _, v1_owner_tok = _mk_user(
        db, f"v1_o_{suffix}@vendor.com", UserRole.VENDOR, vendor_id=v1.id, member_role=VendorMemberRole.OWNER
    )
    _, v1_staff_tok = _mk_user(
        db, f"v1_s_{suffix}@vendor.com", UserRole.VENDOR, vendor_id=v1.id, member_role=VendorMemberRole.STAFF
    )
    _, v2_owner_tok = _mk_user(
        db, f"v2_o_{suffix}@vendor.com", UserRole.VENDOR, vendor_id=v2.id, member_role=VendorMemberRole.OWNER
    )

    deadline = datetime.now(UTC) + timedelta(hours=36)
    req_res = client.post(
        "/api/v1/requirements",
        headers=_auth(proc_tok),
        json={
            "title": f"PO Delivery Test {suffix}",
            "category_id": cat.id,
            "description": "Procurement requirement for full PO receiving & discrepancy verification.",
            "quantity": ordered_qty,
            "unit_of_measure": "EACH",
            "estimated_unit_price": unit_price,
            "specifications": "Deliver in intact protective cartons to Dock A.",
            "delivery_location": "Central Dock A",
            "quotation_deadline": deadline.isoformat(),
            "delivery_target": (date.today() + timedelta(days=12)).isoformat(),
            "criteria": [
                {"name": "Price", "weight": 60, "criterion_type": "PRICE"},
                {"name": "Quality", "weight": 40, "criterion_type": "MANUAL"},
            ],
        },
    )
    assert req_res.status_code == 201, req_res.text
    req = req_res.json()
    req_id = req["id"]
    manual_cid = next(c["id"] for c in req["criteria"] if c["criterion_type"] == "MANUAL")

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
        headers=_auth(v1_owner_tok),
        json={
            "unit_price": unit_price,
            "quantity": ordered_qty,
            "lead_time_days": 7,
            "valid_until": (deadline.date() + timedelta(days=40)).isoformat(),
            "technical_response": "Compliant commercial bid meeting all packaging requirements.",
        },
    ).json()
    q2 = client.post(
        f"/api/v1/invitations/{inv2}/quotation",
        headers=_auth(v2_owner_tok),
        json={
            "unit_price": "150.00",
            "quantity": ordered_qty,
            "lead_time_days": 10,
            "valid_until": (deadline.date() + timedelta(days=40)).isoformat(),
            "technical_response": "Secondary compliant bid meeting packaging requirements.",
        },
    ).json()
    client.post(f"/api/v1/quotations/{q1['id']}/submit", headers=_auth(v1_owner_tok))
    client.post(f"/api/v1/quotations/{q2['id']}/submit", headers=_auth(v2_owner_tok))

    after_deadline = deadline + timedelta(minutes=5)
    with monkeypatch.context() as mp:
        mp.setattr(quotation_service, "now_utc", lambda: after_deadline)
        assert (
            client.post(
                f"/api/v1/requirements/{req_id}/close-quotations", headers=_auth(proc_tok)
            ).status_code
            == 200
        )

    for qid, score in [(q1["id"], 9), (q2["id"], 7)]:
        client.put(
            f"/api/v1/requirements/{req_id}/quotations/{qid}/scores",
            headers=_auth(proc_tok),
            json={
                "scores": [
                    {
                        "criterion_id": manual_cid,
                        "score": score,
                        "justification": "Thorough specification match and reliable logistics plan.",
                    }
                ]
            },
        )

    p_res = client.post(
        f"/api/v1/requirements/{req_id}/recommend",
        headers=_auth(proc_tok),
        json={"quotation_id": q1["id"]},
    )
    purchase_id = p_res.json()["id"]
    assert (
        client.post(
            f"/api/v1/purchases/{purchase_id}/approve",
            headers=_auth(app_tok),
            json={"comment": "Budget verified and delivery schedule approved."},
        ).status_code
        == 200
    )

    po_res = client.post(
        f"/api/v1/purchases/{purchase_id}/purchase-order",
        headers=_auth(proc_tok),
        json={"receiving_officer_id": recv_user.id, "notes": "Standard dock delivery."},
    )
    assert po_res.status_code == 201, po_res.text
    po = po_res.json()
    return {
        "po": po,
        "po_id": po["id"],
        "po_item_id": po["items"][0]["id"],
        "vendor_id": v1.id,
        "proc_tok": proc_tok,
        "app_tok": app_tok,
        "recv_tok": recv_tok,
        "recv_user": recv_user,
        "v1_owner_tok": v1_owner_tok,
        "v1_staff_tok": v1_staff_tok,
    }


def test_po_receipt_requires_ack_and_owner_only(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_issued_po(client, db, monkeypatch, suffix="500002")
    po_id = ctx["po_id"]
    item_id = ctx["po_item_id"]

    # Receipt before acknowledgement -> 409
    pre_ack = client.post(
        f"/api/v1/purchase-orders/{po_id}/receipts",
        headers=_auth(ctx["recv_tok"]),
        data={
            "received_on": date.today().isoformat(),
            "delivery_note_ref": "DN-001",
            "items_json": f'[{{"po_item_id": {item_id}, "received_qty": 5, "accepted_qty": 5, "rejected_qty": 0, "damaged_qty": 0}}]',
        },
        files={"file": ("evidence.pdf", PDF_BYTES, "application/pdf")},
    )
    assert pre_ack.status_code == 409

    # Vendor STAFF cannot acknowledge -> 403
    assert (
        client.post(
            f"/api/v1/purchase-orders/{po_id}/acknowledge", headers=_auth(ctx["v1_staff_tok"])
        ).status_code
        == 403
    )

    # Vendor OWNER acknowledges -> ACKNOWLEDGED
    ack = client.post(
        f"/api/v1/purchase-orders/{po_id}/acknowledge", headers=_auth(ctx["v1_owner_tok"])
    )
    assert ack.status_code == 200
    assert ack.json()["status"] == PurchaseOrderStatus.ACKNOWLEDGED.value


def test_po_overdue_flag_cancel_rules_and_receiver_sod(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_issued_po(client, db, monkeypatch, suffix="500003")
    po_id = ctx["po_id"]

    # Short cancel reason -> 422
    assert (
        client.post(
            f"/api/v1/purchase-orders/{po_id}/cancel",
            headers=_auth(ctx["proc_tok"]),
            json={"reason": "Too short"},
        ).status_code
        == 422
    )

    # Overdue acknowledgement > 5 days past issue
    future_now = datetime.now(UTC) + timedelta(days=6)
    with monkeypatch.context() as mp:
        mp.setattr(purchase_service, "now_utc", lambda: future_now)
        detail = client.get(f"/api/v1/purchase-orders/{po_id}", headers=_auth(ctx["proc_tok"])).json()
        assert detail["acknowledgement_overdue"] is True

    # Assign receiver SoD: procurement owner cannot be receiver
    proc_user = db.query(User).filter(User.email == "proc_500003@vpcm.com").first()
    assert proc_user is not None
    sync_user_roles(db, proc_user, [UserRole.PROCUREMENT_OFFICER.value, UserRole.RECEIVING_OFFICER.value])
    db.commit()
    sod = client.patch(
        f"/api/v1/purchase-orders/{po_id}/receiving-officer",
        headers=_auth(ctx["proc_tok"]),
        json={"receiving_officer_id": proc_user.id},
    )
    assert sod.status_code == 403
    assert sod.json()["error"]["code"] == "SEPARATION_OF_DUTY"

    # Cancel allowed before any receipt
    can = client.post(
        f"/api/v1/purchase-orders/{po_id}/cancel",
        headers=_auth(ctx["proc_tok"]),
        json={"reason": "Budget reallocation cancelled this scheduled workstation order."},
    )
    assert can.status_code == 200
    assert can.json()["status"] == PurchaseOrderStatus.CANCELLED.value


def test_po_over_receipt_tolerance_and_line_validation(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_issued_po(
        client, db, monkeypatch, suffix="500004", tolerance_pct=Decimal("5.00"), ordered_qty=20
    )
    po_id = ctx["po_id"]
    item_id = ctx["po_item_id"]
    client.post(f"/api/v1/purchase-orders/{po_id}/acknowledge", headers=_auth(ctx["v1_owner_tok"]))

    # Mismatched line arithmetic (accepted+rejected+damaged != received) -> 422
    bad_math = client.post(
        f"/api/v1/purchase-orders/{po_id}/receipts",
        headers=_auth(ctx["recv_tok"]),
        data={
            "received_on": date.today().isoformat(),
            "delivery_note_ref": "DN-BAD1",
            "items_json": f'[{{"po_item_id": {item_id}, "received_qty": 10, "accepted_qty": 5, "rejected_qty": 1, "damaged_qty": 0}}]',
        },
        files={"file": ("e.pdf", PDF_BYTES, "application/pdf")},
    )
    assert bad_math.status_code == 422

    # Beyond 5% tolerance (22 > 21) -> 422 OVER_RECEIPT
    over = client.post(
        f"/api/v1/purchase-orders/{po_id}/receipts",
        headers=_auth(ctx["recv_tok"]),
        data={
            "received_on": date.today().isoformat(),
            "delivery_note_ref": "DN-OVER",
            "items_json": f'[{{"po_item_id": {item_id}, "received_qty": 22, "accepted_qty": 22, "rejected_qty": 0, "damaged_qty": 0}}]',
        },
        files={"file": ("e.pdf", PDF_BYTES, "application/pdf")},
    )
    assert over.status_code == 422
    assert over.json()["error"]["code"] == "OVER_RECEIPT"

    # Within 5% tolerance (21 <= 21) -> accepted & FULLY_RECEIVED
    within = client.post(
        f"/api/v1/purchase-orders/{po_id}/receipts",
        headers=_auth(ctx["recv_tok"]),
        data={
            "received_on": date.today().isoformat(),
            "delivery_note_ref": "DN-OK21",
            "items_json": f'[{{"po_item_id": {item_id}, "received_qty": 21, "accepted_qty": 21, "rejected_qty": 0, "damaged_qty": 0}}]',
        },
        files={"file": ("e.pdf", PDF_BYTES, "application/pdf")},
    )
    assert within.status_code == 201
    rec_id = within.json()["id"]

    # Evidence download works & cancel blocked after receipt (409)
    dl = client.get(
        f"/api/v1/purchase-orders/{po_id}/receipts/{rec_id}/evidence",
        headers=_auth(ctx["proc_tok"]),
    )
    assert dl.status_code == 200, dl.text
    assert (
        client.post(
            f"/api/v1/purchase-orders/{po_id}/cancel",
            headers=_auth(ctx["proc_tok"]),
            json={"reason": "Attempt to cancel after goods were already physically received."},
        ).status_code
        == 409
    )


def test_full_delivery_cycle_discrepancy_resolutions_close_and_scorecard(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_issued_po(
        client, db, monkeypatch, suffix="500005", tolerance_pct=Decimal("0.00"), ordered_qty=20
    )
    po_id = ctx["po_id"]
    item_id = ctx["po_item_id"]
    client.post(f"/api/v1/purchase-orders/{po_id}/acknowledge", headers=_auth(ctx["v1_owner_tok"]))

    # Receipt 1: 12 received, 10 accepted, 2 damaged -> PARTIALLY_RECEIVED + auto DAMAGED discrepancy
    r1 = client.post(
        f"/api/v1/purchase-orders/{po_id}/receipts",
        headers=_auth(ctx["recv_tok"]),
        data={
            "received_on": date.today().isoformat(),
            "delivery_note_ref": "DN-PART1",
            "items_json": f'[{{"po_item_id": {item_id}, "received_qty": 12, "accepted_qty": 10, "rejected_qty": 0, "damaged_qty": 2}}]',
        },
        files={"file": ("part1.pdf", PDF_BYTES, "application/pdf")},
    )
    assert r1.status_code == 201

    po_after_r1 = client.get(f"/api/v1/purchase-orders/{po_id}", headers=_auth(ctx["proc_tok"])).json()
    assert po_after_r1["status"] == PurchaseOrderStatus.PARTIALLY_RECEIVED.value
    assert len(po_after_r1["discrepancies"]) == 1
    auto_disc_id = po_after_r1["discrepancies"][0]["id"]

    # Manual discrepancy raised for SHORT shipment of 2 units + write-off resolution
    man_disc = client.post(
        f"/api/v1/purchase-orders/{po_id}/discrepancies",
        headers=_auth(ctx["recv_tok"]),
        json={
            "po_item_id": item_id,
            "discrepancy_type": DiscrepancyType.SHORT.value,
            "description": "Two accessory kits missing from carton #3 per packing list.",
        },
    )
    assert man_disc.status_code == 201
    man_disc_id = man_disc.json()["id"]

    # Resolve auto DAMAGED discrepancy with REPLACEMENT_EXPECTED
    res1 = client.post(
        f"/api/v1/purchase-orders/{po_id}/discrepancies/{auto_disc_id}/resolve",
        headers=_auth(ctx["proc_tok"]),
        json={
            "resolution": DiscrepancyResolution.REPLACEMENT_EXPECTED.value,
            "resolution_comment": "Vendor confirmed dispatch of 2 replacement units on next run.",
        },
    )
    assert res1.status_code == 200

    # Resolve manual discrepancy with WRITTEN_OFF (2 units)
    res2 = client.post(
        f"/api/v1/purchase-orders/{po_id}/discrepancies/{man_disc_id}/resolve",
        headers=_auth(ctx["proc_tok"]),
        json={
            "resolution": DiscrepancyResolution.WRITTEN_OFF.value,
            "written_off_qty": 2,
            "resolution_comment": "Final minor accessory shortage written off by procurement lead.",
        },
    )
    assert res2.status_code == 200

    # Replacement receipt delivers remaining 8 units -> 10 + 8 + 2 written_off = 20 -> FULLY_RECEIVED
    r2 = client.post(
        f"/api/v1/purchase-orders/{po_id}/receipts",
        headers=_auth(ctx["recv_tok"]),
        data={
            "received_on": date.today().isoformat(),
            "delivery_note_ref": "DN-PART2",
            "items_json": f'[{{"po_item_id": {item_id}, "received_qty": 8, "accepted_qty": 8, "rejected_qty": 0, "damaged_qty": 0}}]',
        },
        files={"file": ("part2.pdf", PDF_BYTES, "application/pdf")},
    )
    assert r2.status_code == 201

    po_ready = client.get(f"/api/v1/purchase-orders/{po_id}", headers=_auth(ctx["proc_tok"])).json()
    assert po_ready["status"] == PurchaseOrderStatus.FULLY_RECEIVED.value

    # Close PO -> CLOSED + calculates VendorPerformance
    closed = client.post(f"/api/v1/purchase-orders/{po_id}/close", headers=_auth(ctx["proc_tok"]))
    assert closed.status_code == 200
    assert closed.json()["status"] == PurchaseOrderStatus.CLOSED.value
    perf = closed.json()["performance"]
    assert perf is not None
    assert perf["on_time"] is True
    # 18 accepted / 20 received = 90.00%
    assert Decimal(perf["quality_rate"]) == Decimal("90.00")
    assert perf["discrepancy_count"] == 2

    # Procurement officer rates 1-5 stars
    rated = client.post(
        f"/api/v1/purchase-orders/{po_id}/performance/rate",
        headers=_auth(ctx["proc_tok"]),
        json={
            "officer_rating": 4,
            "officer_comment": "Fast replacement response despite initial transit damage.",
        },
    )
    assert rated.status_code == 200
    assert rated.json()["officer_rating"] == 4

    # Scorecard visible to Procurement with comments, while Vendor sees metrics without officer_comment
    sc_proc = client.get(
        f"/api/v1/vendors/{ctx['vendor_id']}/scorecard", headers=_auth(ctx["proc_tok"])
    ).json()
    assert sc_proc["orders_12m"] == 1
    assert sc_proc["recent_performances"][0]["officer_comment"] is not None

    sc_vendor = client.get(
        f"/api/v1/vendors/{ctx['vendor_id']}/scorecard", headers=_auth(ctx["v1_owner_tok"])
    ).json()
    assert sc_vendor["orders_12m"] == 1
    assert sc_vendor["recent_performances"][0]["officer_comment"] is None


def test_open_discrepancies_block_close_and_credit_agreed(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_issued_po(
        client, db, monkeypatch, suffix="500006", tolerance_pct=Decimal("0.00"), ordered_qty=10
    )
    po_id = ctx["po_id"]
    item_id = ctx["po_item_id"]
    client.post(f"/api/v1/purchase-orders/{po_id}/acknowledge", headers=_auth(ctx["v1_owner_tok"]))

    # Receive 10 total with 8 accepted + 2 rejected -> PARTIALLY_RECEIVED + auto REJECTED discrepancy
    r1 = client.post(
        f"/api/v1/purchase-orders/{po_id}/receipts",
        headers=_auth(ctx["recv_tok"]),
        data={
            "received_on": date.today().isoformat(),
            "delivery_note_ref": "DN-REJ",
            "items_json": f'[{{"po_item_id": {item_id}, "received_qty": 10, "accepted_qty": 8, "rejected_qty": 2, "damaged_qty": 0}}]',
        },
        files={"file": ("rej.pdf", PDF_BYTES, "application/pdf")},
    )
    assert r1.status_code == 201
    disc_id = client.get(f"/api/v1/purchase-orders/{po_id}", headers=_auth(ctx["proc_tok"])).json()[
        "discrepancies"
    ][0]["id"]

    # Force FULLY_RECEIVED to verify OPEN_DISCREPANCIES 409 check on close
    po_row = db.get(PurchaseOrder, po_id)
    assert po_row is not None
    po_row.status = PurchaseOrderStatus.FULLY_RECEIVED.value
    db.commit()

    blk = client.post(f"/api/v1/purchase-orders/{po_id}/close", headers=_auth(ctx["proc_tok"]))
    assert blk.status_code == 409
    assert blk.json()["error"]["code"] == "OPEN_DISCREPANCIES"

    # Credit > line value rejected (422)
    too_big = client.post(
        f"/api/v1/purchase-orders/{po_id}/discrepancies/{disc_id}/resolve",
        headers=_auth(ctx["proc_tok"]),
        json={
            "resolution": DiscrepancyResolution.CREDIT_AGREED.value,
            "credit_amount": "9999.00",
            "resolution_comment": "Trying to issue credit larger than PO item line value.",
        },
    )
    assert too_big.status_code == 422

    # Valid CREDIT_AGREED reduces outstanding
    ok_credit = client.post(
        f"/api/v1/purchase-orders/{po_id}/discrepancies/{disc_id}/resolve",
        headers=_auth(ctx["proc_tok"]),
        json={
            "resolution": DiscrepancyResolution.CREDIT_AGREED.value,
            "credit_amount": "200.00",
            "written_off_qty": 2,
            "resolution_comment": "Vendor issued $200 credit note covering two rejected items.",
        },
    )
    assert ok_credit.status_code == 200
    assert (
        client.post(f"/api/v1/purchase-orders/{po_id}/close", headers=_auth(ctx["proc_tok"])).status_code
        == 200
    )


def test_list_receiving_officers_for_procurement_dropdown(
    client: TestClient, db: Session
) -> None:
    _, proc_tok = _mk_user(db, "proc_ro_list@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    recv_u, recv_tok = _mk_user(db, "recv_ro_list@vpcm.com", UserRole.RECEIVING_OFFICER)
    db.commit()

    res = client.get("/api/v1/receiving-officers", headers=_auth(proc_tok))
    assert res.status_code == 200
    body = res.json()
    assert any(item["id"] == recv_u.id and item["email"] == recv_u.email for item in body)

    # Non-procurement/non-admin user forbidden -> 403
    assert client.get("/api/v1/receiving-officers", headers=_auth(recv_tok)).status_code == 403
