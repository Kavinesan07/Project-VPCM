from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.dbmodel.enums import UserRole, VendorMemberRole, VendorStatus
from app.dbmodel.models import Category, User, Vendor, VendorMember


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_user(
    db: Session,
    email: str,
    role: UserRole,
    *,
    vendor_id: int | None = None,
    member_role: VendorMemberRole = VendorMemberRole.OWNER,
) -> tuple[User, str]:
    user = User(
        email=email,
        password_hash=hash_password("StrongPass123!"),
        full_name=email.split("@")[0],
        role=role.value,
        vendor_id=vendor_id,
        is_active=True,
        email_verified=True,
    )
    db.add(user)
    db.flush()
    if vendor_id is not None:
        db.add(
            VendorMember(
                vendor_id=vendor_id,
                user_id=user.id,
                member_role=member_role.value,
                is_active=True,
            )
        )
    db.commit()
    db.refresh(user)
    return user, create_access_token(user.id)


def _create_vendor(
    db: Session, suffix: str, *, status: VendorStatus = VendorStatus.ACTIVE
) -> tuple[Vendor, str, str]:
    v = Vendor(
        legal_name=f"Vendor {suffix} Corp",
        registration_number=f"RC-{suffix}",
        tax_id=f"TX{suffix}",
        status=status.value,
        version=1,
    )
    db.add(v)
    db.flush()
    _, owner_tok = _create_user(
        db, f"owner_{suffix}@vendor.com", UserRole.VENDOR, vendor_id=v.id, member_role=VendorMemberRole.OWNER
    )
    _, staff_tok = _create_user(
        db, f"staff_{suffix}@vendor.com", UserRole.VENDOR, vendor_id=v.id, member_role=VendorMemberRole.STAFF
    )
    return v, owner_tok, staff_tok


def test_requirement_multiline_items_crud_versions_and_compare(
    client: TestClient, db: Session
) -> None:
    _, proc_tok = _create_user(db, "proc_items@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    cat = Category(name="IT Hardware", is_active=True)
    db.add(cat)
    db.commit()
    db.refresh(cat)

    deadline = datetime.now(UTC) + timedelta(hours=72)
    create_res = client.post(
        "/api/v1/requirements",
        headers=_headers(proc_tok),
        json={
            "title": "Office Workstation Refresh",
            "category_id": cat.id,
            "description": "Multi-line workstation and monitor procurement package.",
            "specifications": "All hardware must carry 3-year next-business-day onsite warranty.",
            "delivery_location": "Main Campus Receiving Dock",
            "quotation_deadline": deadline.isoformat(),
            "delivery_target": (deadline.date() + timedelta(days=14)).isoformat(),
            "criteria": [
                {"name": "Price", "weight": 70, "criterion_type": "PRICE"},
                {"name": "Warranty", "weight": 30, "criterion_type": "MANUAL"},
            ],
            "items": [
                {
                    "description": "Business Laptop 16GB RAM",
                    "quantity": 10,
                    "unit_of_measure": "EACH",
                    "estimated_unit_price": "1250.33",
                },
                {
                    "description": "27-inch USB-C Monitor",
                    "quantity": 5,
                    "unit_of_measure": "EACH",
                    "estimated_unit_price": "399.99",
                },
            ],
        },
    )
    assert create_res.status_code == 201
    req = create_res.json()
    assert req["quantity"] == 15
    assert Decimal(req["estimated_total"]) == Decimal("14503.25")
    assert len(req["items"]) == 2
    req_id = req["id"]

    # Add a 3rd item
    add_res = client.post(
        f"/api/v1/requirements/{req_id}/items",
        headers=_headers(proc_tok),
        json={
            "description": "Ergonomic Docking Station",
            "quantity": 10,
            "unit_of_measure": "EACH",
            "estimated_unit_price": "180.00",
        },
    )
    assert add_res.status_code == 201
    item3_id = add_res.json()["id"]
    assert add_res.json()["line_number"] == 3

    # Patch the 3rd item
    patch_res = client.patch(
        f"/api/v1/requirements/{req_id}/items/{item3_id}",
        headers=_headers(proc_tok),
        json={"quantity": 12, "change_reason": "Updated dock quantity"},
    )
    assert patch_res.status_code == 200
    assert Decimal(patch_res.json()["estimated_total"]) == Decimal("2160.00")

    # Delete the 3rd item
    del_res = client.delete(
        f"/api/v1/requirements/{req_id}/items/{item3_id}",
        headers=_headers(proc_tok),
    )
    assert del_res.status_code == 204

    items_list = client.get(f"/api/v1/requirements/{req_id}/items", headers=_headers(proc_tok))
    assert items_list.status_code == 200
    assert len(items_list.json()) == 2

    versions_res = client.get(f"/api/v1/requirements/{req_id}/versions", headers=_headers(proc_tok))
    assert versions_res.status_code == 200
    assert len(versions_res.json()) == 4

    compare_res = client.get(
        f"/api/v1/requirements/{req_id}/versions/compare?from=1&to=3",
        headers=_headers(proc_tok),
    )
    assert compare_res.status_code == 200
    changed_fields = {d["field"] for d in compare_res.json()["differences"]}
    assert "items" in changed_fields
    assert "estimated_total" in changed_fields


def test_quotation_multiline_items_revisions_superseded_and_versions(
    client: TestClient, db: Session
) -> None:
    _, proc_tok = _create_user(db, "proc_rev@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    _, auditor_tok = _create_user(db, "auditor_rev@vpcm.com", UserRole.AUDITOR)
    v1, v1_owner, v1_staff = _create_vendor(db, "700001")
    v2, v2_owner, _ = _create_vendor(db, "700002")

    cat = Category(name="Networking", is_active=True)
    db.add(cat)
    db.commit()
    db.refresh(cat)

    deadline = datetime.now(UTC) + timedelta(hours=72)
    req_res = client.post(
        "/api/v1/requirements",
        headers=_headers(proc_tok),
        json={
            "title": "Campus Core Switch Bundle",
            "category_id": cat.id,
            "description": "Core switches and fiber SFP modules for campus network upgrade.",
            "specifications": "Managed Layer 3 switches with redundant power supplies.",
            "delivery_location": "NOC Room 202",
            "quotation_deadline": deadline.isoformat(),
            "delivery_target": (deadline.date() + timedelta(days=15)).isoformat(),
            "criteria": [
                {"name": "Price", "weight": 60, "criterion_type": "PRICE"},
                {"name": "Compatibility", "weight": 40, "criterion_type": "MANUAL"},
            ],
            "items": [
                {
                    "description": "48-Port Core Switch",
                    "quantity": 4,
                    "unit_of_measure": "EACH",
                    "estimated_unit_price": "3000.00",
                },
                {
                    "description": "10G SFP+ Transceiver",
                    "quantity": 16,
                    "unit_of_measure": "EACH",
                    "estimated_unit_price": "95.50",
                },
            ],
        },
    )
    assert req_res.status_code == 201
    req = req_res.json()
    req_id = req["id"]
    ri1, ri2 = req["items"][0]["id"], req["items"][1]["id"]

    inv1 = client.post(
        f"/api/v1/requirements/{req_id}/invitations",
        headers=_headers(proc_tok),
        json={"vendor_id": v1.id},
    ).json()["id"]
    inv2 = client.post(
        f"/api/v1/requirements/{req_id}/invitations",
        headers=_headers(proc_tok),
        json={"vendor_id": v2.id},
    ).json()["id"]
    assert client.post(f"/api/v1/requirements/{req_id}/publish", headers=_headers(proc_tok)).status_code == 200

    # Quantity mismatch on line item -> 422
    bad_q = client.post(
        f"/api/v1/invitations/{inv1}/quotation",
        headers=_headers(v1_staff),
        json={
            "lead_time_days": 14,
            "valid_until": (deadline.date() + timedelta(days=45)).isoformat(),
            "technical_response": "Enterprise switches with full 10G SFP+ optics included.",
            "items": [
                {"requirement_item_id": ri1, "unit_price": "2800.00", "quantity": 2},
                {"requirement_item_id": ri2, "unit_price": "85.00", "quantity": 16},
            ],
        },
    )
    assert bad_q.status_code == 422

    # Staff can create & edit draft line items
    q1_res = client.post(
        f"/api/v1/invitations/{inv1}/quotation",
        headers=_headers(v1_staff),
        json={
            "lead_time_days": 14,
            "valid_until": (deadline.date() + timedelta(days=45)).isoformat(),
            "technical_response": "Enterprise switches with full 10G SFP+ optics included.",
            "items": [
                {"requirement_item_id": ri1, "unit_price": "2800.00", "quantity": 4},
                {"requirement_item_id": ri2, "unit_price": "85.00", "quantity": 16},
            ],
        },
    )
    assert q1_res.status_code == 201
    q1 = q1_res.json()
    assert Decimal(q1["total_price"]) == Decimal("12560.00")
    assert len(q1["items"]) == 2
    q1_item1_id = q1["items"][0]["id"]

    # Patch single quotation item
    qi_patch = client.patch(
        f"/api/v1/quotations/{q1['id']}/items/{q1_item1_id}",
        headers=_headers(v1_staff),
        json={"unit_price": "2750.00", "change_reason": "Volume discount"},
    )
    assert qi_patch.status_code == 200
    assert Decimal(qi_patch.json()["line_total"]) == Decimal("11000.00")

    # Staff cannot submit -> 403
    assert (
        client.post(f"/api/v1/quotations/{q1['id']}/submit", headers=_headers(v1_staff)).status_code
        == 403
    )

    # Owner submits rev 1
    sub1 = client.post(f"/api/v1/quotations/{q1['id']}/submit", headers=_headers(v1_owner))
    assert sub1.status_code == 200
    assert sub1.json()["status"] == "SUBMITTED"

    # Staff cannot revise -> 403; Owner revises rev 1 -> old becomes SUPERSEDED, rev 2 DRAFT created
    assert (
        client.post(f"/api/v1/quotations/{q1['id']}/revise", headers=_headers(v1_staff)).status_code
        == 403
    )
    rev2_res = client.post(
        f"/api/v1/quotations/{q1['id']}/revise",
        headers=_headers(v1_owner),
        json={"change_reason": "Further discount"},
    )
    assert rev2_res.status_code == 201
    rev2 = rev2_res.json()
    assert rev2["revision_number"] == 2
    assert rev2["parent_quotation_id"] == q1["id"]
    assert rev2["status"] == "DRAFT"

    old_q = client.get(f"/api/v1/quotations/{q1['id']}", headers=_headers(v1_owner))
    assert old_q.status_code == 200
    assert old_q.json()["status"] == "SUPERSEDED"

    # Update items on rev 2 and submit
    rep_res = client.put(
        f"/api/v1/quotations/{rev2['id']}/items",
        headers=_headers(v1_owner),
        json={
            "items": [
                {"requirement_item_id": ri1, "unit_price": "2500.00", "quantity": 4},
                {"requirement_item_id": ri2, "unit_price": "80.00", "quantity": 16},
            ],
            "change_reason": "Best final pricing",
        },
    )
    assert rep_res.status_code == 200
    assert client.post(f"/api/v1/quotations/{rev2['id']}/submit", headers=_headers(v1_owner)).status_code == 200

    # Vendor 2 submits higher bid
    q2 = client.post(
        f"/api/v1/invitations/{inv2}/quotation",
        headers=_headers(v2_owner),
        json={
            "lead_time_days": 10,
            "valid_until": (deadline.date() + timedelta(days=45)).isoformat(),
            "technical_response": "Alternative Layer 3 switch offering with optics bundle.",
            "items": [
                {"requirement_item_id": ri1, "unit_price": "3100.00", "quantity": 4},
                {"requirement_item_id": ri2, "unit_price": "100.00", "quantity": 16},
            ],
        },
    ).json()
    assert client.post(f"/api/v1/quotations/{q2['id']}/submit", headers=_headers(v2_owner)).status_code == 200

    # Auditor sees all 3 rows (including SUPERSEDED rev 1)
    aud_list = client.get(
        f"/api/v1/requirements/{req_id}/quotations", headers=_headers(auditor_tok)
    )
    assert aud_list.status_code == 200
    assert len(aud_list.json()["quotations"]) == 3

    # Quotation version compare works
    q_ver = client.get(
        f"/api/v1/quotations/{rev2['id']}/versions/compare?from=1&to=2",
        headers=_headers(v1_owner),
    )
    assert q_ver.status_code == 200
    assert any(d["field"] == "total_price" for d in q_ver.json()["differences"])
