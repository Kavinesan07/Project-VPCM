from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.rbac import sync_user_roles
from app.core.security import create_access_token, hash_password
from app.dbmodel.enums import PurchaseStatus, UserRole, VendorMemberRole, VendorStatus
from app.dbmodel.models import Category, PurchaseApproval, User, Vendor, VendorMember
from app.schemas.purchase import ApprovalDecisionRequest
from app.services import purchase_service, quotation_service
from tests.conftest import TestingSessionLocal


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _mk_user(
    db: Session,
    email: str,
    role: UserRole,
    *,
    vendor_id: int | None = None,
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
                member_role=VendorMemberRole.OWNER.value,
                is_active=True,
            )
        )
    db.commit()
    db.refresh(u)
    return u, create_access_token(u.id)


def _mk_vendor(db: Session, suffix: str, *, status: VendorStatus = VendorStatus.ACTIVE) -> tuple[Vendor, str]:
    v = Vendor(
        legal_name=f"Eval Vendor {suffix}",
        registration_number=f"RC-{suffix}",
        tax_id=f"TX500{suffix}",
        status=status.value,
        version=1,
    )
    db.add(v)
    db.flush()
    _, tok = _mk_user(db, f"vo_{suffix}@vendor.com", UserRole.VENDOR, vendor_id=v.id)
    return v, tok


def _setup_closed_panel_req(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    *,
    suffix: str,
    unit_price_1: str = "100.00",
    unit_price_2: str = "120.00",
    qty: int = 10,
) -> dict:
    proc, proc_tok = _mk_user(db, f"proc_{suffix}@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    e1, e1_tok = _mk_user(db, f"eval1_{suffix}@vpcm.com", UserRole.EVALUATOR)
    e2, e2_tok = _mk_user(db, f"eval2_{suffix}@vpcm.com", UserRole.EVALUATOR)
    e3, e3_tok = _mk_user(db, f"eval3_{suffix}@vpcm.com", UserRole.EVALUATOR)

    cat = Category(name=f"Panel Cat {suffix}", is_active=True)
    db.add(cat)
    db.commit()
    db.refresh(cat)

    v1, v1_tok = _mk_vendor(db, f"8{suffix[1:]}")
    v2, v2_tok = _mk_vendor(db, f"9{suffix[1:]}")

    deadline = datetime.now(UTC) + timedelta(hours=36)
    req = client.post(
        "/api/v1/requirements",
        headers=_auth(proc_tok),
        json={
            "title": f"Panel Evaluation Pkg {suffix}",
            "category_id": cat.id,
            "description": "Evaluation panel and conflict of interest workflow test package.",
            "quantity": qty,
            "unit_of_measure": "EACH",
            "estimated_unit_price": unit_price_1,
            "specifications": "Deliver enterprise hardware and multi-year SLA.",
            "delivery_location": "Main Warehouse",
            "quotation_deadline": deadline.isoformat(),
            "delivery_target": (deadline.date() + timedelta(days=14)).isoformat(),
            "criteria": [
                {"name": "Price", "weight": 50, "criterion_type": "PRICE"},
                {"name": "Technical", "weight": 50, "criterion_type": "MANUAL"},
            ],
        },
    ).json()
    req_id = req["id"]
    manual_cid = next(c["id"] for c in req["criteria"] if c["criterion_type"] == "MANUAL")

    # Owner cannot sit on own evaluation panel
    sync_user_roles(db, proc, [UserRole.PROCUREMENT_OFFICER.value, UserRole.EVALUATOR.value])
    db.commit()
    sod_panel = client.put(
        f"/api/v1/requirements/{req_id}/evaluators",
        headers=_auth(proc_tok),
        json={"evaluator_ids": [proc.id, e1.id]},
    )
    assert sod_panel.status_code == 422

    # Assign 3 valid evaluators
    assert (
        client.put(
            f"/api/v1/requirements/{req_id}/evaluators",
            headers=_auth(proc_tok),
            json={"evaluator_ids": [e1.id, e2.id, e3.id]},
        ).status_code
        == 200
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

    q1 = client.post(
        f"/api/v1/invitations/{inv1}/quotation",
        headers=_auth(v1_tok),
        json={
            "unit_price": unit_price_1,
            "quantity": qty,
            "lead_time_days": 10,
            "valid_until": (deadline.date() + timedelta(days=45)).isoformat(),
            "technical_response": "Primary bidder technical response exceeding minimum specs.",
        },
    ).json()
    q2 = client.post(
        f"/api/v1/invitations/{inv2}/quotation",
        headers=_auth(v2_tok),
        json={
            "unit_price": unit_price_2,
            "quantity": qty,
            "lead_time_days": 8,
            "valid_until": (deadline.date() + timedelta(days=45)).isoformat(),
            "technical_response": "Secondary bidder technical response meeting minimum specs.",
        },
    ).json()
    client.post(f"/api/v1/quotations/{q1['id']}/submit", headers=_auth(v1_tok))
    client.post(f"/api/v1/quotations/{q2['id']}/submit", headers=_auth(v2_tok))

    after_deadline = deadline + timedelta(minutes=5)
    with monkeypatch.context() as mp:
        mp.setattr(quotation_service, "now_utc", lambda: after_deadline)
        assert (
            client.post(
                f"/api/v1/requirements/{req_id}/close-quotations", headers=_auth(proc_tok)
            ).status_code
            == 200
        )

    return {
        "req_id": req_id,
        "manual_cid": manual_cid,
        "proc_tok": proc_tok,
        "e1": e1,
        "e1_tok": e1_tok,
        "e2": e2,
        "e2_tok": e2_tok,
        "e3": e3,
        "e3_tok": e3_tok,
        "v1": v1,
        "v2": v2,
        "q1": q1,
        "q2": q2,
    }


def test_panel_conflict_declaration_filtering_and_averaging(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_closed_panel_req(client, db, monkeypatch, suffix="81001")
    req_id = ctx["req_id"]

    # Before filing declaration -> 403 DECLARATION_REQUIRED
    pre_decl = client.get(
        f"/api/v1/requirements/{req_id}/quotations", headers=_auth(ctx["e1_tok"])
    )
    assert pre_decl.status_code == 403
    assert pre_decl.json()["error"]["code"] == "DECLARATION_REQUIRED"

    # e1 declares conflict with v1; e2 & e3 declare no conflict
    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/conflict-declarations",
            headers=_auth(ctx["e1_tok"]),
            json={
                "has_conflict": True,
                "conflicted_vendor_ids": [ctx["v1"].id],
                "statement_confirmed": True,
                "notes": "Previously consulted for Vendor 1.",
            },
        ).status_code
        == 201
    )
    for tok in (ctx["e2_tok"], ctx["e3_tok"]):
        assert (
            client.post(
                f"/api/v1/requirements/{req_id}/conflict-declarations",
                headers=_auth(tok),
                json={"has_conflict": False, "conflicted_vendor_ids": [], "statement_confirmed": True},
            ).status_code
            == 201
        )

    # e1 cannot see v1 quotation in list or detail (404)
    e1_list = client.get(
        f"/api/v1/requirements/{req_id}/quotations", headers=_auth(ctx["e1_tok"])
    ).json()
    assert [q["id"] for q in e1_list["quotations"]] == [ctx["q2"]["id"]]
    assert (
        client.get(f"/api/v1/quotations/{ctx['q1']['id']}", headers=_auth(ctx["e1_tok"])).status_code
        == 404
    )

    # e2 scores q1=8, e3 scores q1=9 -> average manual = 8.50 (price score = 10.00 -> weighted 92.50)
    # e1, e2, e3 score q2 = 6, 7, 8 -> average = 7.00
    score_map = [
        (ctx["e1_tok"], [(ctx["q2"]["id"], 6)]),
        (ctx["e2_tok"], [(ctx["q1"]["id"], 8), (ctx["q2"]["id"], 7)]),
        (ctx["e3_tok"], [(ctx["q1"]["id"], 9), (ctx["q2"]["id"], 8)]),
    ]
    for tok, entries in score_map:
        for qid, s in entries:
            res = client.put(
                f"/api/v1/requirements/{req_id}/quotations/{qid}/scores",
                headers=_auth(tok),
                json={
                    "scores": [
                        {
                            "criterion_id": ctx["manual_cid"],
                            "score": s,
                            "justification": "Evaluated technical compliance against all RFP specs.",
                        }
                    ]
                },
            )
            assert res.status_code == 200, res.text

    # Recommendation blocked until all evaluators lock scores via submit
    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/recommend",
            headers=_auth(ctx["proc_tok"]),
            json={"quotation_id": ctx["q1"]["id"]},
        ).status_code
        == 409
    )

    for tok in (ctx["e1_tok"], ctx["e2_tok"], ctx["e3_tok"]):
        sub = client.post(
            f"/api/v1/requirements/{req_id}/evaluations/submit", headers=_auth(tok)
        )
        assert sub.status_code == 200

    # Evaluator cannot edit scores after submit lock -> 409
    assert (
        client.put(
            f"/api/v1/requirements/{req_id}/quotations/{ctx['q2']['id']}/scores",
            headers=_auth(ctx["e1_tok"]),
            json={
                "scores": [
                    {
                        "criterion_id": ctx["manual_cid"],
                        "score": 10,
                        "justification": "Attempted post-submit score mutation should fail.",
                    }
                ]
            },
        ).status_code
        == 409
    )

    # Evaluator cannot approve purchase (403 SoD)
    p_res = client.post(
        f"/api/v1/requirements/{req_id}/recommend",
        headers=_auth(ctx["proc_tok"]),
        json={"quotation_id": ctx["q1"]["id"]},
    )
    assert p_res.status_code == 201
    pid = p_res.json()["id"]
    sync_user_roles(db, ctx["e1"], [UserRole.EVALUATOR.value, UserRole.APPROVER.value])
    ctx["e1"].approval_limit = Decimal("500000.00")
    db.commit()
    sod_app = client.post(
        f"/api/v1/purchases/{pid}/approve",
        headers=_auth(ctx["e1_tok"]),
        json={"comment": "Evaluator attempting approval should hit SoD."},
    )
    assert sod_app.status_code == 403
    assert sod_app.json()["error"]["code"] == "SEPARATION_OF_DUTY"


def test_insufficient_evaluators_after_conflict_and_add_evaluator(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_closed_panel_req(client, db, monkeypatch, suffix="81002")
    req_id = ctx["req_id"]

    # All 3 assigned evaluators declare conflict with v1 -> 0 non-conflicted evaluators left!
    for tok in (ctx["e1_tok"], ctx["e2_tok"], ctx["e3_tok"]):
        client.post(
            f"/api/v1/requirements/{req_id}/conflict-declarations",
            headers=_auth(tok),
            json={"has_conflict": True, "conflicted_vendor_ids": [ctx["v1"].id], "statement_confirmed": True},
        )

    # e1, e2, e3 score only non-conflicted q2, all submit
    for tok, qids in [
        (ctx["e1_tok"], [ctx["q2"]["id"]]),
        (ctx["e2_tok"], [ctx["q2"]["id"]]),
        (ctx["e3_tok"], [ctx["q2"]["id"]]),
    ]:
        for qid in qids:
            client.put(
                f"/api/v1/requirements/{req_id}/quotations/{qid}/scores",
                headers=_auth(tok),
                json={
                    "scores": [
                        {
                            "criterion_id": ctx["manual_cid"],
                            "score": 8,
                            "justification": "Compliant offering evaluated independently.",
                        }
                    ]
                },
            )
        client.post(f"/api/v1/requirements/{req_id}/evaluations/submit", headers=_auth(tok))

    # Recommendation blocked with INSUFFICIENT_EVALUATORS (409) when 0 non-conflicted evaluators exist
    bad_rec = client.post(
        f"/api/v1/requirements/{req_id}/recommend",
        headers=_auth(ctx["proc_tok"]),
        json={"quotation_id": ctx["q1"]["id"]},
    )
    assert bad_rec.status_code == 409
    assert bad_rec.json()["error"]["code"] == "INSUFFICIENT_EVALUATORS"

    # Owner adds a 4th evaluator to satisfy >= 1 non-conflicted rule
    e4, _ = _mk_user(db, "eval4_81002@vpcm.com", UserRole.EVALUATOR)
    added = client.post(
        f"/api/v1/requirements/{req_id}/evaluators",
        headers=_auth(ctx["proc_tok"]),
        json={"evaluator_id": e4.id},
    )
    assert added.status_code == 201


def test_large_purchase_senior_finance_new_round_and_restricted_po_block(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Amount = 60,000 * 10 = 600,000 > 500,000 -> Band 3 (2 approvers incl. Senior Finance)
    ctx = _setup_closed_panel_req(
        client, db, monkeypatch, suffix="81003", unit_price_1="60000.00", unit_price_2="70000.00", qty=10
    )
    req_id = ctx["req_id"]

    # Clean declarations & scores & submit
    for tok in (ctx["e1_tok"], ctx["e2_tok"], ctx["e3_tok"]):
        client.post(
            f"/api/v1/requirements/{req_id}/conflict-declarations",
            headers=_auth(tok),
            json={"has_conflict": False, "conflicted_vendor_ids": [], "statement_confirmed": True},
        )
        for qid, s in [(ctx["q1"]["id"], 9), (ctx["q2"]["id"], 7)]:
            client.put(
                f"/api/v1/requirements/{req_id}/quotations/{qid}/scores",
                headers=_auth(tok),
                json={
                    "scores": [
                        {
                            "criterion_id": ctx["manual_cid"],
                            "score": s,
                            "justification": "Solid pricing and technical delivery terms verified.",
                        }
                    ]
                },
            )
        client.post(f"/api/v1/requirements/{req_id}/evaluations/submit", headers=_auth(tok))

    p = client.post(
        f"/api/v1/requirements/{req_id}/recommend",
        headers=_auth(ctx["proc_tok"]),
        json={"quotation_id": ctx["q1"]["id"]},
    ).json()
    pid = p["id"]
    assert p["required_approvals"] == 2
    assert p["requires_senior_finance"] is True

    _, a1_tok = _mk_user(db, "a1_81003@vpcm.com", UserRole.APPROVER, approval_limit=Decimal("1000000.00"))
    _, a2_tok = _mk_user(db, "a2_81003@vpcm.com", UserRole.APPROVER, approval_limit=Decimal("1000000.00"))
    _, sf_tok = _mk_user(
        db, "sf_81003@vpcm.com", UserRole.SENIOR_FINANCE_APPROVER, approval_limit=Decimal("1000000.00")
    )

    assert (
        client.post(
            f"/api/v1/purchases/{pid}/approve",
            headers=_auth(a1_tok),
            json={"comment": "First ordinary approval verified against Q3 budget."},
        ).status_code
        == 200
    )

    # 2nd slot MUST be Senior Finance -> 409 SENIOR_APPROVAL_REQUIRED
    no_sf = client.post(
        f"/api/v1/purchases/{pid}/approve",
        headers=_auth(a2_tok),
        json={"comment": "Second ordinary approver should be blocked."},
    )
    assert no_sf.status_code == 409
    assert no_sf.json()["error"]["code"] == "SENIOR_APPROVAL_REQUIRED"

    # Reject ends round -> Procurement reopens round 2 -> approved by a1 + sf
    assert (
        client.post(
            f"/api/v1/purchases/{pid}/reject",
            headers=_auth(sf_tok),
            json={"comment": "Clarify multi-year payment milestone schedule first."},
        ).status_code
        == 200
    )

    reopened = client.post(f"/api/v1/purchases/{pid}/new-round", headers=_auth(ctx["proc_tok"]))
    assert reopened.status_code == 200
    assert reopened.json()["approval_round"] == 2

    assert (
        client.post(
            f"/api/v1/purchases/{pid}/approve",
            headers=_auth(a1_tok),
            json={"comment": "Milestone schedule updated and verified in round 2."},
        ).status_code
        == 200
    )
    app_sf = client.post(
        f"/api/v1/purchases/{pid}/approve",
        headers=_auth(sf_tok),
        json={"comment": "Senior Finance final sign-off for >500k purchase."},
    )
    assert app_sf.status_code == 200
    assert app_sf.json()["status"] == PurchaseStatus.APPROVED.value

    # Restricted vendor blocks PO issuance (409), then succeeds once ACTIVE again
    v1_row = db.get(Vendor, ctx["v1"].id)
    assert v1_row is not None
    v1_row.status = VendorStatus.RESTRICTED.value
    db.commit()

    recv, _ = _mk_user(db, "recv_81003@vpcm.com", UserRole.RECEIVING_OFFICER)
    assert (
        client.post(
            f"/api/v1/purchases/{pid}/purchase-order",
            headers=_auth(ctx["proc_tok"]),
            json={"receiving_officer_id": recv.id},
        ).status_code
        == 409
    )

    v1_row.status = VendorStatus.ACTIVE.value
    db.commit()
    assert (
        client.post(
            f"/api/v1/purchases/{pid}/purchase-order",
            headers=_auth(ctx["proc_tok"]),
            json={"receiving_officer_id": recv.id},
        ).status_code
        == 201
    )


def test_concurrent_same_approver_race_lock(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _setup_closed_panel_req(
        client, db, monkeypatch, suffix="81004", unit_price_1="50.00", unit_price_2="70.00", qty=10
    )
    req_id = ctx["req_id"]
    for tok in (ctx["e1_tok"], ctx["e2_tok"], ctx["e3_tok"]):
        client.post(
            f"/api/v1/requirements/{req_id}/conflict-declarations",
            headers=_auth(tok),
            json={"has_conflict": False, "conflicted_vendor_ids": [], "statement_confirmed": True},
        )
        for qid in (ctx["q1"]["id"], ctx["q2"]["id"]):
            client.put(
                f"/api/v1/requirements/{req_id}/quotations/{qid}/scores",
                headers=_auth(tok),
                json={
                    "scores": [
                        {
                            "criterion_id": ctx["manual_cid"],
                            "score": 8,
                            "justification": "Verified line pricing and delivery terms.",
                        }
                    ]
                },
            )
        client.post(f"/api/v1/requirements/{req_id}/evaluations/submit", headers=_auth(tok))

    pid = client.post(
        f"/api/v1/requirements/{req_id}/recommend",
        headers=_auth(ctx["proc_tok"]),
        json={"quotation_id": ctx["q1"]["id"]},
    ).json()["id"]
    app_user, _ = _mk_user(
        db, "race_app@vpcm.com", UserRole.APPROVER, approval_limit=Decimal("250000.00")
    )
    app_uid = app_user.id

    def _hit() -> int:
        with TestingSessionLocal() as thread_db:
            thread_user = thread_db.get(User, app_uid)
            assert thread_user is not None
            try:
                purchase_service.approve_purchase(
                    thread_db,
                    thread_user,
                    pid,
                    ApprovalDecisionRequest(
                        comment="Concurrent approval race protection test request."
                    ),
                )
                return 200
            except AppError as exc:
                thread_db.rollback()
                return exc.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda _: _hit(), range(2)))

    assert codes.count(200) == 1
    assert codes.count(409) == 1
    approval_count = db.scalar(
        select(func.count()).select_from(PurchaseApproval).where(PurchaseApproval.purchase_id == pid)
    )
    assert approval_count == 1


def test_single_evaluator_and_none_panel_choice(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, proc_tok = _mk_user(db, "proc_single@vpcm.com", UserRole.PROCUREMENT_OFFICER)
    e1, e1_tok = _mk_user(db, "eval_single@vpcm.com", UserRole.EVALUATOR)
    v1, v1_tok = _mk_vendor(db, "810091")
    v2, v2_tok = _mk_vendor(db, "810092")
    cat = Category(name="Flexible Panel Cat", is_active=True)
    db.add(cat)
    db.commit()
    db.refresh(cat)

    # Available evaluators endpoint returns active evaluators by name/email
    avail = client.get("/api/v1/evaluators", headers=_auth(proc_tok))
    assert avail.status_code == 200
    assert any(row["id"] == e1.id and row["email"] == e1.email for row in avail.json())

    deadline = datetime.now(UTC) + timedelta(hours=36)
    req = client.post(
        "/api/v1/requirements",
        headers=_auth(proc_tok),
        json={
            "title": "Flexible Single Evaluator Requirement",
            "category_id": cat.id,
            "description": "Allow procurement officer to pick 0, 1, or 2+ evaluators freely.",
            "quantity": 5,
            "unit_of_measure": "EACH",
            "estimated_unit_price": "100.00",
            "specifications": "Flexible panel validation requirement spec text.",
            "delivery_location": "Main Warehouse",
            "quotation_deadline": deadline.isoformat(),
            "delivery_target": (deadline.date() + timedelta(days=10)).isoformat(),
            "criteria": [
                {"name": "Price", "weight": 60, "criterion_type": "PRICE"},
                {"name": "Technical", "weight": 40, "criterion_type": "MANUAL"},
            ],
        },
    ).json()
    req_id = req["id"]
    mcid = next(c["id"] for c in req["criteria"] if c["criterion_type"] == "MANUAL")

    # Officer can clear panel to 0 evaluators (None)
    clr = client.put(
        f"/api/v1/requirements/{req_id}/evaluators",
        headers=_auth(proc_tok),
        json={"evaluator_ids": []},
    )
    assert clr.status_code == 200
    assert clr.json() == []

    # Officer can assign exactly 1 evaluator
    one = client.put(
        f"/api/v1/requirements/{req_id}/evaluators",
        headers=_auth(proc_tok),
        json={"evaluator_ids": [e1.id]},
    )
    assert one.status_code == 200
    assert [row["evaluator_id"] for row in one.json()] == [e1.id]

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
            "unit_price": "90.00",
            "quantity": 5,
            "lead_time_days": 5,
            "valid_until": (deadline.date() + timedelta(days=40)).isoformat(),
            "technical_response": "Primary single-evaluator test bid offer meeting requirements.",
        },
    ).json()
    q2 = client.post(
        f"/api/v1/invitations/{inv2}/quotation",
        headers=_auth(v2_tok),
        json={
            "unit_price": "110.00",
            "quantity": 5,
            "lead_time_days": 7,
            "valid_until": (deadline.date() + timedelta(days=40)).isoformat(),
            "technical_response": "Secondary single-evaluator test bid offer meeting requirements.",
        },
    ).json()
    client.post(f"/api/v1/quotations/{q1['id']}/submit", headers=_auth(v1_tok))
    client.post(f"/api/v1/quotations/{q2['id']}/submit", headers=_auth(v2_tok))

    monkeypatch.setattr(
        "app.services.quotation_service.now_utc", lambda: deadline + timedelta(minutes=5)
    )
    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/close-quotations",
            headers=_auth(proc_tok),
        ).status_code
        == 200
    )

    # Single evaluator declares no conflict, scores both, submits
    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/conflict-declarations",
            headers=_auth(e1_tok),
            json={"has_conflict": False, "conflicted_vendor_ids": [], "statement_confirmed": True},
        ).status_code
        == 201
    )
    for qid in (q1["id"], q2["id"]):
        assert (
            client.put(
                f"/api/v1/requirements/{req_id}/quotations/{qid}/scores",
                headers=_auth(e1_tok),
                json={
                    "scores": [
                        {
                            "criterion_id": mcid,
                            "score": 8,
                            "justification": "Verified single-evaluator technical submission.",
                        }
                    ]
                },
            ).status_code
            == 200
        )
    assert (
        client.post(
            f"/api/v1/requirements/{req_id}/evaluations/submit",
            headers=_auth(e1_tok),
        ).status_code
        == 200
    )

    # Officer recommends immediately with just 1 evaluator (no 2-evaluator block)
    rec = client.post(
        f"/api/v1/requirements/{req_id}/recommend",
        headers=_auth(proc_tok),
        json={"quotation_id": q1["id"]},
    )
    assert rec.status_code == 201, rec.text
    assert rec.json()["status"] == "PENDING_APPROVAL"
    pid = rec.json()["id"]

    # Approver approves -> Procurement Officer receives completion notifications
    _, app_tok = _mk_user(
        db, "app_single@vpcm.com", UserRole.APPROVER, approval_limit=Decimal("50000.00")
    )
    app_res = client.post(
        f"/api/v1/purchases/{pid}/approve",
        headers=_auth(app_tok),
        json={"comment": "Approved within budget for single-evaluator flow."},
    )
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "APPROVED"

    proc_notifs = client.get("/api/v1/notifications?unread=false", headers=_auth(proc_tok)).json()
    events = {n["event_type"] for n in proc_notifs}
    assert "QUOTATION_SUBMITTED" in events
    assert "EVALUATION_COMPLETED" in events
    assert "PURCHASE_APPROVED" in events
