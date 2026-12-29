import json
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import app
from app.core.rbac import sync_user_roles
from app.core.security import create_access_token, hash_password
from app.dbmodel.enums import DocumentDecision, DocumentType, UserRole, VendorStatus
from app.dbmodel.models import User, Vendor, VendorDocument


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _mk_user(db: Session, email: str, role: UserRole) -> str:
    u = User(
        email=email,
        password_hash=hash_password("StrongPass123!"),
        full_name=email.split("@")[0],
        role=role.value,
        is_active=True,
        email_verified=True,
    )
    db.add(u)
    db.flush()
    sync_user_roles(db, u, [role.value])
    db.commit()
    db.refresh(u)
    return create_access_token(u.id)


def test_v1_openapi_snapshot_backward_compatibility() -> None:
    snap_path = Path(__file__).resolve().parents[2] / "docs" / "openapi-v1.json"
    frozen = json.loads(snap_path.read_text(encoding="utf-8"))
    live = app.openapi()

    live_paths = live.get("paths", {})
    for path, methods_spec in frozen.get("paths", {}).items():
        assert path in live_paths, f"Frozen v1 path removed: {path}"
        for method in methods_spec:
            assert method in live_paths[path], f"Frozen method {method.upper()} {path} removed"


def test_v2_vendor_detail_matches_v1_auth_and_compliance_issues(
    client: TestClient, db: Session
) -> None:
    tok = _mk_user(db, "cm_v2@vpcm.com", UserRole.COMPLIANCE_MANAGER)
    v = Vendor(
        legal_name="V2 Contract Supply Ltd",
        registration_number="RC-777888",
        tax_id="TX777888999",
        bank_name="Demo Bank",
        bank_account_last4="4321",
        status=VendorStatus.RESTRICTED.value,
        version=1,
    )
    db.add(v)
    db.flush()
    u_id = db.scalar(select(User.id).limit(1)) or 1
    db.add(
        VendorDocument(
            vendor_id=v.id,
            uploaded_by=u_id,
            document_type=DocumentType.TAX_CERTIFICATE.value,
            original_filename="tax.pdf",
            stored_filename="tax.pdf",
            content_type="application/pdf",
            file_size=1024,
            decision=DocumentDecision.VERIFIED.value,
            expires_on=date.today() - timedelta(days=5),
            is_current=True,
        )
    )
    db.commit()

    v1 = client.get(f"/api/v1/vendors/{v.id}", headers=_auth(tok))
    v2 = client.get(f"/api/v2/vendors/{v.id}", headers=_auth(tok))
    assert v1.status_code == 200
    assert v2.status_code == 200

    body = v2.json()
    assert body["id"] == str(v.id)
    assert body["status"]["code"] == "RESTRICTED"
    assert body["compliance"]["is_eligible"] is False
    assert "TAX_CERTIFICATE_EXPIRED" in body["compliance"]["issues"]
    assert body["bank"]["account_masked"] == "****4321"
    assert body["links"]["self"] == f"/api/v2/vendors/{v.id}"


def test_api_v3_returns_404_standard_error(client: TestClient) -> None:
    res = client.get("/api/v3/vendors/1")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "NOT_FOUND"


def test_security_headers_and_request_id_present(client: TestClient) -> None:
    res = client.get("/health")
    assert res.status_code == 200
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "default-src 'self'" in (res.headers.get("Content-Security-Policy") or "")
    assert "max-age=" in (res.headers.get("Strict-Transport-Security") or "")
    assert res.headers.get("X-Request-ID")


def test_dashboard_metrics_work_for_all_10_roles(client: TestClient, db: Session) -> None:
    for role in UserRole:
        if role == UserRole.VENDOR:
            v = Vendor(legal_name="Dash Vendor", status=VendorStatus.DRAFT.value, version=1)
            db.add(v)
            db.flush()
            u = User(
                email=f"dash_{role.value.lower()}@vpcm.com",
                password_hash=hash_password("StrongPass123!"),
                full_name=role.value,
                role=role.value,
                vendor_id=v.id,
                is_active=True,
                email_verified=True,
            )
            db.add(u)
            db.flush()
            sync_user_roles(db, u, [role.value])
            db.commit()
            tok = create_access_token(u.id)
        else:
            tok = _mk_user(db, f"dash_{role.value.lower()}@vpcm.com", role)

        res = client.get("/api/v1/dashboard", headers=_auth(tok))
        assert res.status_code == 200
        assert res.json()["role"] == role.value
        assert isinstance(res.json()["counts"], dict)
