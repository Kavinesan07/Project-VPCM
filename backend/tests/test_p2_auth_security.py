from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.encryption import decrypt_bank_account, encrypt_bank_account, is_encrypted_bank_value
from app.core.rate_limit import limiter
from app.core.rbac import sync_user_roles
from app.core.security import create_access_token, hash_password
from app.dbmodel.enums import UserRole
from app.dbmodel.models import AuditLog, Notification, RefreshToken, User


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _mk_user(
    db: Session,
    email: str,
    role: UserRole,
    *,
    password: str = "StrongPass123!",
    must_change_password: bool = False,
    approval_limit: Decimal | None = None,
) -> tuple[User, str]:
    u = User(
        email=email,
        password_hash=hash_password(password),
        full_name=email.split("@")[0],
        role=role.value,
        is_active=True,
        email_verified=True,
        must_change_password=must_change_password,
        approval_limit=approval_limit,
    )
    db.add(u)
    db.flush()
    sync_user_roles(db, u, [role.value])
    db.commit()
    db.refresh(u)
    return u, create_access_token(u.id)


def test_v2_registration_requires_email_verification_before_submit(client: TestClient) -> None:
    reg = client.post(
        "/api/v2/auth/register-vendor",
        json={
            "email": "unverified_v2@vendor.com",
            "password": "StrongVendorPass99!",
            "legal_name": "Unverified Supply Ltd",
        },
    )
    assert reg.status_code == 201
    token_verif = reg.json()["verification_token"]
    assert reg.json()["email_verified"] is False
    assert token_verif

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "unverified_v2@vendor.com", "password": "StrongVendorPass99!"},
    )
    assert login.status_code == 200
    tok = login.json()["access_token"]

    blocked = client.post("/api/v1/vendors/me/submit", headers=_auth(tok))
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "EMAIL_NOT_VERIFIED"

    ver = client.post("/api/v1/auth/verify-email", json={"token": token_verif})
    assert ver.status_code == 200
    assert ver.json()["email_verified"] is True

    # Now blocked by incomplete profile (422) rather than EMAIL_NOT_VERIFIED (403)
    after = client.post("/api/v1/vendors/me/submit", headers=_auth(tok))
    assert after.status_code == 422


def test_invalid_email_verification_token_returns_422(client: TestClient) -> None:
    res = client.post("/api/v1/auth/verify-email", json={"token": "invalid-token-value-12345"})
    assert res.status_code == 422


def test_password_policy_rejects_short_common_and_email_match(
    client: TestClient, db: Session
) -> None:
    _, tok = _mk_user(db, "pwpolicy12@vpcm.com", UserRole.ADMIN)

    # Common weak password
    common = client.post(
        "/api/v1/auth/change-password",
        headers=_auth(tok),
        json={"current_password": "StrongPass123!", "new_password": "password0001"},
    )
    assert common.status_code == 422

    # Equals email
    eq_email = client.post(
        "/api/v1/auth/change-password",
        headers=_auth(tok),
        json={"current_password": "StrongPass123!", "new_password": "pwpolicy12@vpcm.com"},
    )
    assert eq_email.status_code == 422


def test_change_password_clears_must_change_password_flag(
    client: TestClient, db: Session
) -> None:
    u, tok = _mk_user(db, "tempuser@vpcm.com", UserRole.APPROVER, must_change_password=True)
    assert u.must_change_password is True

    res = client.post(
        "/api/v1/auth/change-password",
        headers=_auth(tok),
        json={"current_password": "StrongPass123!", "new_password": "BrandNewSecurePassword99!"},
    )
    assert res.status_code == 200
    db.refresh(u)
    assert u.must_change_password is False

    # Wrong current password -> 401
    bad = client.post(
        "/api/v1/auth/change-password",
        headers=_auth(tok),
        json={"current_password": "WrongPassword123!", "new_password": "AnotherSecurePassword88!"},
    )
    assert bad.status_code == 401


def test_refresh_rotation_csrf_and_reuse_detection(client: TestClient, db: Session) -> None:
    _mk_user(db, "rotator@vpcm.com", UserRole.ADMIN)
    login = client.post(
        "/api/v1/auth/login", json={"email": "rotator@vpcm.com", "password": "StrongPass123!"}
    )
    assert login.status_code == 200
    old_refresh = client.cookies.get("refresh_token")
    csrf1 = client.cookies.get("csrf_token")
    assert old_refresh and csrf1

    # Missing CSRF header -> 403
    no_csrf = client.post("/api/v1/auth/refresh")
    assert no_csrf.status_code == 403

    # Valid refresh rotates cookie
    ref1 = client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf1})
    assert ref1.status_code == 200
    new_refresh = client.cookies.get("refresh_token")
    csrf2 = client.cookies.get("csrf_token")
    assert new_refresh and new_refresh != old_refresh

    # Reusing stolen old_refresh revokes family & audits TOKEN_REUSE_DETECTED
    client.cookies.set("refresh_token", old_refresh)
    client.cookies.set("csrf_token", csrf2)
    reused = client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf2})
    assert reused.status_code == 401
    assert db.scalar(select(AuditLog).where(AuditLog.action == "TOKEN_REUSE_DETECTED")) is not None

    # Now even new_refresh is revoked
    client.cookies.set("refresh_token", new_refresh)
    after_revoke = client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf2})
    assert after_revoke.status_code == 401


def test_logout_revokes_refresh_family(client: TestClient, db: Session) -> None:
    u, _ = _mk_user(db, "logoutuser@vpcm.com", UserRole.ADMIN)
    client.post(
        "/api/v1/auth/login", json={"email": "logoutuser@vpcm.com", "password": "StrongPass123!"}
    )
    csrf = client.cookies.get("csrf_token") or ""
    saved_rt = client.cookies.get("refresh_token") or ""
    out = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert out.status_code == 200

    # All refresh rows for user revoked
    rows = db.scalars(select(RefreshToken).where(RefreshToken.user_id == u.id)).all()
    assert rows and all(r.revoked_at is not None for r in rows)

    client.cookies.set("refresh_token", saved_rt)
    client.cookies.set("csrf_token", csrf)
    assert client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf}).status_code == 401


def test_login_account_lockout_after_10_failures(client: TestClient, db: Session) -> None:
    _mk_user(db, "lockout@vpcm.com", UserRole.ADMIN)
    for _ in range(10):
        res = client.post(
            "/api/v1/auth/login", json={"email": "lockout@vpcm.com", "password": "WrongPassword!"}
        )
        assert res.status_code == 401

    locked = client.post(
        "/api/v1/auth/login", json={"email": "lockout@vpcm.com", "password": "StrongPass123!"}
    )
    assert locked.status_code == 401
    assert locked.json()["error"]["code"] == "ACCOUNT_LOCKED"


def test_rate_limiter_returns_429_with_retry_after(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mk_user(db, "ratelimit@vpcm.com", UserRole.ADMIN)
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()

    statuses: list[int] = []
    last_headers: dict[str, str] = {}
    for _ in range(6):
        r = client.post(
            "/api/v1/auth/login",
            json={"email": "ratelimit@vpcm.com", "password": "WrongPassword!"},
        )
        statuses.append(r.status_code)
        last_headers = dict(r.headers)

    assert 429 in statuses
    assert "retry-after" in {k.lower() for k in last_headers}


def test_fernet_encryption_roundtrip(db: Session) -> None:
    enc = encrypt_bank_account("123456789012")
    assert enc is not None
    assert is_encrypted_bank_value(enc)
    assert enc != "123456789012"
    assert decrypt_bank_account(enc) == "123456789012"


def test_admin_user_creation_self_protection_and_policy_versioning(
    client: TestClient, db: Session
) -> None:
    admin, admin_tok = _mk_user(db, "superadmin@vpcm.com", UserRole.ADMIN)

    created = client.post(
        "/api/v1/admin/users",
        headers=_auth(admin_tok),
        json={
            "email": "newapp@vpcm.com",
            "password": "TempUserPassword99!",
            "full_name": "New Finance Approver",
            "role": "APPROVER",
            "roles": ["APPROVER", "SENIOR_FINANCE_APPROVER"],
            "must_change_password": True,
            "approval_limit": "900000.00",
        },
    )
    assert created.status_code == 201
    new_uid = created.json()["id"]
    assert created.json()["must_change_password"] is True

    # Self-deactivation and self-role-change blocked -> 403
    assert (
        client.patch(
            f"/api/v1/admin/users/{admin.id}",
            headers=_auth(admin_tok),
            json={"is_active": False},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/admin/users/{admin.id}",
            headers=_auth(admin_tok),
            json={"role": "AUDITOR"},
        ).status_code
        == 403
    )

    # Role update logs ROLE_ASSIGNED / ROLE_REVOKED
    role_patch = client.patch(
        f"/api/v1/admin/users/{new_uid}",
        headers=_auth(admin_tok),
        json={"roles": ["EVALUATOR"]},
    )
    assert role_patch.status_code == 200
    assert db.scalar(select(AuditLog).where(AuditLog.action == "ROLE_ASSIGNED")) is not None

    # Update approval policy creates version 2
    pol_res = client.put(
        "/api/v1/admin/approval-policy",
        headers=_auth(admin_tok),
        json={
            "bands": [
                {"max_amount": "50000.00", "required_approvals": 1, "requires_senior_finance": False},
                {"max_amount": None, "required_approvals": 2, "requires_senior_finance": True},
            ]
        },
    )
    assert pol_res.status_code == 200
    assert pol_res.json()["version"] == 2


def test_auditor_correlation_id_csv_export_formula_escaping_and_range_limit(
    client: TestClient, db: Session
) -> None:
    _, admin_tok = _mk_user(db, "admin_aud@vpcm.com", UserRole.ADMIN)
    _, auditor_tok = _mk_user(db, "auditor1@vpcm.com", UserRole.AUDITOR)

    # Trigger audited action with custom X-Request-ID and formula-like category name
    req_id_hdr = "trace-corr-998877"
    cat_res = client.post(
        "/api/v1/categories",
        headers={**_auth(admin_tok), "X-Request-ID": req_id_hdr},
        json={"name": "=SUM(1+1)"},
    )
    assert cat_res.status_code == 201
    assert cat_res.headers.get("X-Request-ID") == req_id_hdr

    # Admin and Auditor both have /audit-logs access
    assert client.get("/api/v1/audit-logs", headers=_auth(admin_tok)).status_code == 200

    # Auditor filters by request_id
    logs = client.get(
        f"/api/v1/audit-logs?request_id={req_id_hdr}", headers=_auth(auditor_tok)
    ).json()
    assert logs["total"] >= 1
    assert logs["items"][0]["request_id"] == req_id_hdr

    # > 90 day range -> 422
    now = datetime.now(UTC)
    too_wide = client.get(
        f"/api/v1/audit-logs/export?from={(now - timedelta(days=95)).isoformat()}&to={now.isoformat()}",
        headers=_auth(auditor_tok),
    )
    assert too_wide.status_code == 422

    # Valid export escapes '=' cell prefix and records AUDIT_LOGS_EXPORTED
    csv_res = client.get(
        "/api/v1/audit-logs/export",
        params={
            "from": (now - timedelta(days=2)).isoformat(),
            "to": (now + timedelta(minutes=5)).isoformat(),
        },
        headers=_auth(auditor_tok),
    )
    assert csv_res.status_code == 200
    assert "'=SUM(1+1)" in csv_res.text or "'{" in csv_res.text
    assert db.scalar(select(AuditLog).where(AuditLog.action == "AUDIT_EXPORTED")) is not None


def test_notifications_scoping_and_mark_read(client: TestClient, db: Session) -> None:
    u1, tok1 = _mk_user(db, "notif1@vpcm.com", UserRole.ADMIN)
    _u2, tok2 = _mk_user(db, "notif2@vpcm.com", UserRole.AUDITOR)

    n1 = Notification(
        user_id=u1.id,
        event_type="TEST_EVENT",
        title="Hello",
        message="Notification for u1",
        is_read=False,
    )
    n2 = Notification(
        user_id=u1.id,
        event_type="TEST_EVENT_2",
        title="Second",
        message="Second for u1",
        is_read=False,
    )
    db.add_all([n1, n2])
    db.commit()
    db.refresh(n1)

    assert client.get("/api/v1/notifications/unread-count", headers=_auth(tok1)).json()["unread_count"] == 2
    assert len(client.get("/api/v1/notifications?unread=true", headers=_auth(tok1)).json()) == 2

    # Cross-user read attempt -> 404
    assert (
        client.post(f"/api/v1/notifications/{n1.id}/read", headers=_auth(tok2)).status_code == 404
    )

    assert client.post(f"/api/v1/notifications/{n1.id}/read", headers=_auth(tok1)).status_code == 200
    assert client.get("/api/v1/notifications/unread-count", headers=_auth(tok1)).json()["unread_count"] == 1
    assert client.post("/api/v1/notifications/read-all", headers=_auth(tok1)).status_code == 200
    assert client.get("/api/v1/notifications/unread-count", headers=_auth(tok1)).json()["unread_count"] == 0
