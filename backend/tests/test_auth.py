from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.dbmodel.enums import UserRole
from app.dbmodel.models import AuditLog, User, Vendor, VendorVersion


def _create_user(
    db: Session,
    *,
    email: str,
    password: str = "Password123!",
    role: UserRole = UserRole.ADMIN,
    is_active: bool = True,
) -> User:
    user = User(
        email=email,
        password_hash=hash_password(password),
        full_name="Test User",
        role=role.value,
        is_active=is_active,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_vendor_registration_success(client: TestClient, db: Session) -> None:
    response = client.post(
        "/api/v1/auth/register-vendor",
        json={
            "email": "  NewVendor@Example.COM ",
            "password": "StrongPass123",
            "legal_name": "  Acme Supplies Ltd  ",
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "newvendor@example.com"
    assert data["legal_name"] == "Acme Supplies Ltd"
    assert data["role"] == "VENDOR"
    assert data["vendor_status"] == "DRAFT"

    vendor = db.get(Vendor, data["vendor_id"])
    assert vendor is not None
    assert vendor.version == 1

    v1 = db.scalar(select(VendorVersion).where(VendorVersion.vendor_id == vendor.id))
    assert v1 is not None
    assert v1.version_number == 1

    audit = db.scalar(select(AuditLog).where(AuditLog.action == "VENDOR_REGISTERED"))
    assert audit is not None


def test_vendor_registration_duplicate_email_returns_422(client: TestClient) -> None:
    payload = {
        "email": "dup@example.com",
        "password": "StrongPass123",
        "legal_name": "First Vendor Ltd",
    }
    first = client.post("/api/v1/auth/register-vendor", json=payload)
    assert first.status_code == 201

    second = client.post(
        "/api/v1/auth/register-vendor",
        json={
            "email": "DUP@example.com",
            "password": "StrongPass123",
            "legal_name": "Second Vendor Ltd",
        },
    )
    assert second.status_code == 422
    assert second.json()["error"]["code"] == "VALIDATION_ERROR"


def test_vendor_registration_rejects_blank_and_unknown_fields(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register-vendor",
        json={
            "email": "valid@example.com",
            "password": "        ",
            "legal_name": "   ",
            "role": "ADMIN",
        },
    )
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    fields = {d["field"] for d in body["error"]["details"]}
    assert {"password", "legal_name", "role"} <= fields


def test_login_success_and_me_endpoint(client: TestClient) -> None:
    client.post(
        "/api/v1/auth/register-vendor",
        json={
            "email": "login@example.com",
            "password": "StrongPass123",
            "legal_name": "Login Vendor Co",
        },
    )
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": "LOGIN@example.com", "password": "StrongPass123"},
    )
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]

    me_res = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "login@example.com"
    assert me_res.json()["role"] == "VENDOR"


def test_wrong_password_and_unknown_email_give_same_401(client: TestClient) -> None:
    client.post(
        "/api/v1/auth/register-vendor",
        json={
            "email": "real@example.com",
            "password": "StrongPass123",
            "legal_name": "Real Vendor Co",
        },
    )
    bad_pw = client.post(
        "/api/v1/auth/login",
        json={"email": "real@example.com", "password": "WrongPassword"},
    )
    bad_email = client.post(
        "/api/v1/auth/login",
        json={"email": "missing@example.com", "password": "WrongPassword"},
    )
    assert bad_pw.status_code == 401
    assert bad_email.status_code == 401
    assert bad_pw.json()["error"]["message"] == bad_email.json()["error"]["message"]


def test_inactive_user_existing_token_returns_401(client: TestClient, db: Session) -> None:
    user = _create_user(db, email="deactivated@example.com", is_active=True)
    token = create_access_token(user.id)

    ok = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200

    user.is_active = False
    db.commit()

    denied = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert denied.status_code == 401
    assert denied.json()["error"]["code"] == "UNAUTHORIZED"


def test_me_without_or_invalid_token_returns_401(client: TestClient) -> None:
    assert client.get("/api/v1/me").status_code == 401
    assert (
        client.get("/api/v1/me", headers={"Authorization": "Bearer not-a-jwt"}).status_code
        == 401
    )
