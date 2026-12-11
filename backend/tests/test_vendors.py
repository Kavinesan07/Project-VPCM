import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.dbmodel.enums import UserRole
from app.dbmodel.models import User

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register_and_login_vendor(
    client: TestClient,
    *,
    email: str,
    legal_name: str = "Acme Supplies Ltd",
    password: str = "StrongPass123!",
) -> tuple[int, str]:
    reg = client.post(
        "/api/v1/auth/register-vendor",
        json={"email": email, "password": password, "legal_name": legal_name},
    )
    assert reg.status_code == 201, reg.text
    vendor_id = reg.json()["vendor_id"]

    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200, login.text
    return vendor_id, login.json()["access_token"]


def _create_internal_user(
    db: Session,
    *,
    email: str,
    role: UserRole,
) -> tuple[User, str]:
    user = User(
        email=email,
        password_hash=hash_password("Password123!"),
        full_name=email.split("@")[0],
        role=role.value,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user, create_access_token(user.id)


def _valid_profile_payload(version: int, suffix: str = "100001") -> dict:
    return {
        "version": version,
        "registration_number": f"RC-{suffix}",
        "tax_id": f"TX100{suffix}",
        "organization_type": "PRIVATE_LIMITED",
        "address_line": "123 Market Street",
        "city": "Demoville",
        "contact_name": "Jane Doe",
        "business_email": f"biz{suffix}@vendor.com",
        "phone": f"+15551{suffix}",
        "bank_name": "Demo Bank",
        "bank_account_number": f"987654{suffix}",
        "declaration_accepted": True,
    }


def _upload_all_three_docs(client: TestClient, headers: dict[str, str]) -> dict[str, int]:
    doc_ids: dict[str, int] = {}
    for doc_type in ("REGISTRATION_CERTIFICATE", "TAX_CERTIFICATE", "BANK_PROOF"):
        res = client.post(
            "/api/v1/vendors/me/documents",
            headers=headers,
            data={"document_type": doc_type},
            files={"file": (f"{doc_type.lower()}.pdf", PDF_BYTES, "application/pdf")},
        )
        assert res.status_code == 201, res.text
        doc_ids[doc_type] = res.json()["id"]
    return doc_ids


def test_tests_use_vpcm_test_database(db: Session) -> None:
    current_db = db.execute(text("SELECT DB_NAME()")).scalar()
    assert current_db == "VPCM_TEST"


def test_draft_with_only_registration_fields_saves(client: TestClient) -> None:
    vendor_id, token = _register_and_login_vendor(client, email="draft@vendor.com")
    me = client.get("/api/v1/vendors/me", headers=_auth_header(token))
    assert me.status_code == 200
    body = me.json()
    assert body["id"] == vendor_id
    assert body["status"] == "DRAFT"
    assert body["legal_name"] == "Acme Supplies Ltd"
    assert body["version"] == 1


def test_invalid_registration_number_returns_422(client: TestClient) -> None:
    _, token = _register_and_login_vendor(client, email="badreg@vendor.com")
    res = client.patch(
        "/api/v1/vendors/me",
        headers=_auth_header(token),
        json={"version": 1, "registration_number": "REG-123"},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


def test_invalid_tax_id_returns_422(client: TestClient) -> None:
    _, token = _register_and_login_vendor(client, email="badtax@vendor.com")
    res = client.patch(
        "/api/v1/vendors/me",
        headers=_auth_header(token),
        json={"version": 1, "tax_id": "TX123"},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


def test_invalid_phone_returns_422(client: TestClient) -> None:
    _, token = _register_and_login_vendor(client, email="badphone@vendor.com")
    res = client.patch(
        "/api/v1/vendors/me",
        headers=_auth_header(token),
        json={"version": 1, "phone": "5551234567"},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


def test_invalid_business_email_returns_422(client: TestClient) -> None:
    _, token = _register_and_login_vendor(client, email="bademail@vendor.com")
    res = client.patch(
        "/api/v1/vendors/me",
        headers=_auth_header(token),
        json={"version": 1, "business_email": "not-an-email"},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


def test_duplicate_registration_number_returns_422(client: TestClient) -> None:
    _, token1 = _register_and_login_vendor(client, email="v1@vendor.com", legal_name="Vendor One")
    _, token2 = _register_and_login_vendor(client, email="v2@vendor.com", legal_name="Vendor Two")

    ok = client.patch(
        "/api/v1/vendors/me",
        headers=_auth_header(token1),
        json={"version": 1, "registration_number": "RC-222222", "tax_id": "TX222222222"},
    )
    assert ok.status_code == 200

    dup = client.patch(
        "/api/v1/vendors/me",
        headers=_auth_header(token2),
        json={"version": 1, "registration_number": "RC-222222"},
    )
    assert dup.status_code == 422
    assert dup.json()["error"]["details"][0]["field"] == "registration_number"


def test_submit_without_bank_proof_returns_422_and_stays_draft(client: TestClient) -> None:
    _, token = _register_and_login_vendor(client, email="nobankdoc@vendor.com")
    headers = _auth_header(token)

    patch = client.patch("/api/v1/vendors/me", headers=headers, json=_valid_profile_payload(1))
    assert patch.status_code == 200

    for doc_type in ("REGISTRATION_CERTIFICATE", "TAX_CERTIFICATE"):
        up = client.post(
            "/api/v1/vendors/me/documents",
            headers=headers,
            data={"document_type": doc_type},
            files={"file": (f"{doc_type}.pdf", PDF_BYTES, "application/pdf")},
        )
        assert up.status_code == 201

    submit = client.post("/api/v1/vendors/me/submit", headers=headers)
    assert submit.status_code == 422
    assert submit.json()["error"]["code"] == "VALIDATION_ERROR"

    me = client.get("/api/v1/vendors/me", headers=headers)
    assert me.json()["status"] == "DRAFT"


def test_submit_without_declaration_returns_422(client: TestClient) -> None:
    _, token = _register_and_login_vendor(client, email="nodecl@vendor.com")
    headers = _auth_header(token)

    payload = _valid_profile_payload(1, suffix="100002")
    payload["declaration_accepted"] = False
    assert client.patch("/api/v1/vendors/me", headers=headers, json=payload).status_code == 200
    _upload_all_three_docs(client, headers)

    submit = client.post("/api/v1/vendors/me/submit", headers=headers)
    assert submit.status_code == 422
    fields = {d["field"] for d in submit.json()["error"]["details"]}
    assert "declaration_accepted" in fields


def test_upload_exe_and_fake_pdf_return_422(client: TestClient) -> None:
    _, token = _register_and_login_vendor(client, email="badfile@vendor.com")
    headers = _auth_header(token)

    exe_res = client.post(
        "/api/v1/vendors/me/documents",
        headers=headers,
        data={"document_type": "BANK_PROOF"},
        files={"file": ("malware.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert exe_res.status_code == 422

    fake_pdf = client.post(
        "/api/v1/vendors/me/documents",
        headers=headers,
        data={"document_type": "BANK_PROOF"},
        files={"file": ("fake.pdf", b"NOT_A_REAL_PDF", "application/pdf")},
    )
    assert fake_pdf.status_code == 422


def test_upload_over_5mb_returns_422(client: TestClient) -> None:
    _, token = _register_and_login_vendor(client, email="bigfile@vendor.com")
    oversized = b"%PDF-1.4\n" + b"0" * (5 * 1024 * 1024)
    res = client.post(
        "/api/v1/vendors/me/documents",
        headers=_auth_header(token),
        data={"document_type": "BANK_PROOF"},
        files={"file": ("huge.pdf", oversized, "application/pdf")},
    )
    assert res.status_code == 422


def test_bank_account_masked_in_all_responses_and_versions(
    client: TestClient, db: Session
) -> None:
    vendor_id, token = _register_and_login_vendor(client, email="mask@vendor.com")
    headers = _auth_header(token)
    _, admin_token = _create_internal_user(db, email="admin@vpcm.com", role=UserRole.ADMIN)

    patch = client.patch(
        "/api/v1/vendors/me",
        headers=headers,
        json={"version": 1, "bank_account_number": "123456789012"},
    )
    assert patch.status_code == 200
    assert patch.json()["bank_account_number"] == "****9012"

    me = client.get("/api/v1/vendors/me", headers=headers)
    assert me.json()["bank_account_number"] == "****9012"

    detail = client.get(f"/api/v1/vendors/{vendor_id}", headers=_auth_header(admin_token))
    assert detail.status_code == 200
    assert detail.json()["bank_account_number"] == "****9012"

    versions = client.get(f"/api/v1/vendors/{vendor_id}/versions", headers=headers)
    assert versions.status_code == 200
    assert versions.json()[0]["snapshot"]["bank_account_number"] == "****9012"


def test_stale_vendor_patch_returns_409_and_leaves_data_unchanged(client: TestClient) -> None:
    _, token = _register_and_login_vendor(client, email="stale@vendor.com")
    headers = _auth_header(token)

    first = client.patch(
        "/api/v1/vendors/me",
        headers=headers,
        json={"version": 1, "city": "FirstCity"},
    )
    assert first.status_code == 200
    assert first.json()["version"] == 2

    stale = client.patch(
        "/api/v1/vendors/me",
        headers=headers,
        json={"version": 1, "city": "OverwrittenCity"},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "STALE_VERSION"

    me = client.get("/api/v1/vendors/me", headers=headers)
    assert me.json()["city"] == "FirstCity"
    assert me.json()["version"] == 2


def test_each_patch_creates_new_version(client: TestClient) -> None:
    vendor_id, token = _register_and_login_vendor(client, email="versions@vendor.com")
    headers = _auth_header(token)

    assert client.patch("/api/v1/vendors/me", headers=headers, json={"version": 1, "city": "CityA"}).status_code == 200
    assert client.patch("/api/v1/vendors/me", headers=headers, json={"version": 2, "city": "CityB"}).status_code == 200

    versions = client.get(f"/api/v1/vendors/{vendor_id}/versions", headers=headers)
    assert versions.status_code == 200
    nums = [v["version_number"] for v in versions.json()]
    assert nums == [3, 2, 1]


def test_second_officer_start_verification_returns_409_already_assigned(
    client: TestClient, db: Session
) -> None:
    vendor_id, v_token = _register_and_login_vendor(client, email="queue@vendor.com")
    v_headers = _auth_header(v_token)
    assert client.patch("/api/v1/vendors/me", headers=v_headers, json=_valid_profile_payload(1, "100003")).status_code == 200
    _upload_all_three_docs(client, v_headers)
    assert client.post("/api/v1/vendors/me/submit", headers=v_headers).status_code == 200

    _, off1_token = _create_internal_user(db, email="off1@vpcm.com", role=UserRole.VERIFICATION_OFFICER)
    _, off2_token = _create_internal_user(db, email="off2@vpcm.com", role=UserRole.VERIFICATION_OFFICER)

    s1 = client.post(f"/api/v1/vendors/{vendor_id}/start-verification", headers=_auth_header(off1_token))
    assert s1.status_code == 200
    assert s1.json()["status"] == "UNDER_VERIFICATION"

    s2 = client.post(f"/api/v1/vendors/{vendor_id}/start-verification", headers=_auth_header(off2_token))
    assert s2.status_code == 409
    assert s2.json()["error"]["code"] == "ALREADY_ASSIGNED"


def test_approve_with_unverified_document_returns_409(client: TestClient, db: Session) -> None:
    vendor_id, v_token = _register_and_login_vendor(client, email="unverified@vendor.com")
    v_headers = _auth_header(v_token)
    assert client.patch("/api/v1/vendors/me", headers=v_headers, json=_valid_profile_payload(1, "100004")).status_code == 200
    doc_ids = _upload_all_three_docs(client, v_headers)
    assert client.post("/api/v1/vendors/me/submit", headers=v_headers).status_code == 200

    _, off_token = _create_internal_user(db, email="off@vpcm.com", role=UserRole.VERIFICATION_OFFICER)
    off_headers = _auth_header(off_token)
    assert client.post(f"/api/v1/vendors/{vendor_id}/start-verification", headers=off_headers).status_code == 200

    # Verify only 2 of 3 docs
    for dt in ("REGISTRATION_CERTIFICATE", "BANK_PROOF"):
        res = client.post(
            f"/api/v1/vendors/{vendor_id}/documents/{doc_ids[dt]}/decision",
            headers=off_headers,
            json={"decision": "VERIFIED"},
        )
        assert res.status_code == 200

    approve = client.post(f"/api/v1/vendors/{vendor_id}/approve", headers=off_headers)
    assert approve.status_code == 409
    assert approve.json()["error"]["code"] == "INVALID_TRANSITION"


def test_return_edit_resubmit_goes_back_to_same_verifier_and_approves(
    client: TestClient, db: Session
) -> None:
    vendor_id, v_token = _register_and_login_vendor(client, email="resubmit@vendor.com")
    v_headers = _auth_header(v_token)
    assert client.patch("/api/v1/vendors/me", headers=v_headers, json=_valid_profile_payload(1, "100005")).status_code == 200
    doc_ids = _upload_all_three_docs(client, v_headers)
    assert client.post("/api/v1/vendors/me/submit", headers=v_headers).status_code == 200

    off, off_token = _create_internal_user(db, email="off_main@vpcm.com", role=UserRole.VERIFICATION_OFFICER)
    off_headers = _auth_header(off_token)
    assert client.post(f"/api/v1/vendors/{vendor_id}/start-verification", headers=off_headers).status_code == 200

    # Verify 2 docs, reject TAX_CERTIFICATE
    for dt in ("REGISTRATION_CERTIFICATE", "BANK_PROOF"):
        assert (
            client.post(
                f"/api/v1/vendors/{vendor_id}/documents/{doc_ids[dt]}/decision",
                headers=off_headers,
                json={"decision": "VERIFIED"},
            ).status_code
            == 200
        )
    assert (
        client.post(
            f"/api/v1/vendors/{vendor_id}/documents/{doc_ids['TAX_CERTIFICATE']}/decision",
            headers=off_headers,
            json={"decision": "REJECTED", "comment": "Tax certificate is blurry and unreadable."},
        ).status_code
        == 200
    )

    ret = client.post(
        f"/api/v1/vendors/{vendor_id}/return",
        headers=off_headers,
        json={"comment": "Please upload a clearer tax certificate."},
    )
    assert ret.status_code == 200
    assert ret.json()["status"] == "NEEDS_CORRECTION"

    # Vendor uploads new TAX_CERTIFICATE (PNG) & resubmits
    new_tax = client.post(
        "/api/v1/vendors/me/documents",
        headers=v_headers,
        data={"document_type": "TAX_CERTIFICATE"},
        files={"file": ("tax_clear.png", PNG_BYTES, "image/png")},
    )
    assert new_tax.status_code == 201
    new_tax_id = new_tax.json()["id"]
    assert new_tax.json()["decision"] is None

    resubmit = client.post("/api/v1/vendors/me/submit", headers=v_headers)
    assert resubmit.status_code == 200
    assert resubmit.json()["status"] == "UNDER_VERIFICATION"
    assert resubmit.json()["verifier_id"] == off.id

    # Verify replacement tax doc and approve
    assert (
        client.post(
            f"/api/v1/vendors/{vendor_id}/documents/{new_tax_id}/decision",
            headers=off_headers,
            json={"decision": "VERIFIED"},
        ).status_code
        == 200
    )
    approve = client.post(f"/api/v1/vendors/{vendor_id}/approve", headers=off_headers)
    assert approve.status_code == 200
    assert approve.json()["status"] == "APPROVED"

    # Editing an APPROVED profile -> 409
    locked = client.patch(
        "/api/v1/vendors/me",
        headers=v_headers,
        json={"version": resubmit.json()["version"], "city": "LockedCity"},
    )
    assert locked.status_code == 409


def test_vendor_isolation_profile_and_document_download_return_404(
    client: TestClient, db: Session
) -> None:
    vendor_a_id, token_a = _register_and_login_vendor(client, email="va@vendor.com", legal_name="Vendor A")
    vendor_b_id, token_b = _register_and_login_vendor(client, email="vb@vendor.com", legal_name="Vendor B")
    doc_b_ids = _upload_all_three_docs(client, _auth_header(token_b))

    # Vendor A cannot view Vendor B's profile, versions, or download Vendor B's document
    assert client.get(f"/api/v1/vendors/{vendor_b_id}", headers=_auth_header(token_a)).status_code == 404
    assert client.get(f"/api/v1/vendors/{vendor_b_id}/versions", headers=_auth_header(token_a)).status_code == 404
    assert (
        client.get(
            f"/api/v1/documents/{doc_b_ids['BANK_PROOF']}/download",
            headers=_auth_header(token_a),
        ).status_code
        == 404
    )

    # Vendor B CAN download own document
    own_dl = client.get(
        f"/api/v1/documents/{doc_b_ids['BANK_PROOF']}/download",
        headers=_auth_header(token_b),
    )
    assert own_dl.status_code == 200
    assert own_dl.content == PDF_BYTES

    # Procurement Officer cannot view DRAFT vendor (404) and cannot download documents (403)
    _, proc_token = _create_internal_user(db, email="proc@vpcm.com", role=UserRole.PROCUREMENT_OFFICER)
    assert client.get(f"/api/v1/vendors/{vendor_a_id}", headers=_auth_header(proc_token)).status_code == 404
    assert (
        client.get(
            f"/api/v1/documents/{doc_b_ids['BANK_PROOF']}/download",
            headers=_auth_header(proc_token),
        ).status_code
        == 403
    )


def test_cloudinary_upload_and_authorized_download(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import settings
    from app.services import storage_service

    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "demo-cloud")
    monkeypatch.setattr(settings, "CLOUDINARY_API_KEY", "123456")
    monkeypatch.setattr(settings, "CLOUDINARY_API_SECRET", "secret-key")

    captured: dict = {}

    def fake_upload(file_obj, **kwargs):
        captured["data"] = file_obj.read()
        captured["kwargs"] = kwargs
        return {"secure_url": "https://res.cloudinary.com/demo-cloud/image/upload/v1/test.png"}

    class FakeResp:
        status_code = 200
        content = PNG_BYTES

    monkeypatch.setattr(storage_service.cloudinary.uploader, "upload", fake_upload)
    monkeypatch.setattr(storage_service.httpx, "get", lambda url, timeout=20.0: FakeResp())

    _, token = _register_and_login_vendor(client, email="cloud@vendor.com")
    up = client.post(
        "/api/v1/vendors/me/documents",
        headers=_auth_header(token),
        data={"document_type": "BANK_PROOF"},
        files={"file": ("bank.png", PNG_BYTES, "image/png")},
    )
    assert up.status_code == 201
    assert captured["data"] == PNG_BYTES
    assert captured["kwargs"]["resource_type"] == "image"

    doc_id = up.json()["id"]
    dl = client.get(f"/api/v1/documents/{doc_id}/download", headers=_auth_header(token))
    assert dl.status_code == 200
    assert dl.content == PNG_BYTES
