"""
Phase 8A — Security Hardening & Nexar Credential Cleanup Regression Suite.

Tests strictly offline (0 external DigiKey/Nexar/Gemini API requests):
1. Unauthenticated access blocked with HTTP 401 across protected routers.
2. Public registration privilege escalation prevented (role='admin' ignored -> role='user').
3. Administrator-only user management, role updates, self-demotion guard, and password resets.
4. Invalid, tampered, missing-exp, and expired JWT tokens rejected with HTTP 401.
5. Cross-user BOM resource ownership violations blocked (BOM, items, process, lifecycle batch, reports, risk).
6. Unauthorized mapping & alias verification/modification rejected with HTTP 403.
7. Secure production configuration validation rejects default/weak secrets, bad algorithms, and wildcard CORS.
8. DigiKey independence and live readiness after removing NEXAR_* from local backend/.env.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.v1.deps import get_current_user
from app.config import INSECURE_DEFAULT_SECRET_KEY, Settings, settings
from app.core.security import create_access_token, hash_password, verify_password
from app.main import app


@pytest.fixture()
def raw_client():
    """
    TestClient with NO get_current_user override so real JWT authentication and
    RBAC dependencies execute end-to-end against the isolated test database.
    """
    prev_override = app.dependency_overrides.pop(get_current_user, None)
    try:
        with TestClient(app) as client:
            yield client
    finally:
        if prev_override is not None:
            app.dependency_overrides[get_current_user] = prev_override


def _register_and_login(client: TestClient, prefix: str, requested_role: str | None = None) -> tuple[dict, str]:
    uid = uuid.uuid4().hex[:8]
    username = f"{prefix}_{uid}"
    email = f"{username}@example.com"
    password = f"SecPass!{uid}99"
    body = {"username": username, "email": email, "password": password}
    if requested_role is not None:
        body["role"] = requested_role
    reg = client.post("/api/v1/auth/register", json=body)
    assert reg.status_code == 201, reg.text
    login = client.post("/api/v1/auth/login", data={"username": username, "password": password})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    return reg.json(), token


def _admin_headers() -> dict[str, str]:
    # Uses isolated conftest seeded admin ('test-admin-id') with valid JWT
    token = create_access_token("test-admin-id", expires_delta=timedelta(minutes=15))
    return {"Authorization": f"Bearer {token}"}


def test_1_unauthorized_access_blocked_across_protected_endpoints(raw_client: TestClient):
    endpoints = [
        ("GET", "/api/v1/users/me"),
        ("GET", "/api/v1/auth/users"),
        ("GET", "/api/v1/part-mappings/"),
        ("GET", "/api/v1/part-mappings/nonexistent-id"),
        ("POST", "/api/v1/part-mappings/"),
        ("PUT", "/api/v1/part-mappings/nonexistent-id"),
        ("POST", "/api/v1/part-mappings/nonexistent-id/verify"),
        ("DELETE", "/api/v1/part-mappings/nonexistent-id"),
        ("GET", "/api/v1/identity-resolution/summary"),
        ("GET", "/api/v1/identity-resolution/records"),
        ("GET", "/api/v1/aliases/"),
        ("PUT", "/api/v1/aliases/nonexistent-id?verification_status=VERIFIED"),
        ("POST", "/api/v1/aliases/candidates/nonexistent-id/convert"),
        ("GET", "/api/v1/bom"),
        ("GET", "/api/v1/bom/nonexistent-id"),
        ("GET", "/api/v1/lifecycle/provider/info"),
        ("POST", "/api/v1/lifecycle/batch/nonexistent-id"),
        ("GET", "/api/v1/dashboard/overview"),
        ("GET", "/api/v1/reports/bom/nonexistent-id/availability"),
        ("GET", "/api/v1/risk/bom-item/nonexistent-id"),
    ]
    for method, path in endpoints:
        resp = raw_client.request(method, path)
        assert resp.status_code == 401, f"Expected 401 for {method} {path}, got {resp.status_code}"

    # /health stays public without leaking raw exception trace strings
    health = raw_client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "online"


def test_2_and_3_privilege_escalation_blocked_and_admin_role_management(raw_client: TestClient):
    # Malicious self-registration requesting role="admin" must be downgraded server-side to "user"
    evil_user, evil_token = _register_and_login(raw_client, "evil", requested_role="admin")
    assert evil_user["role"] == "user"
    evil_headers = {"Authorization": f"Bearer {evil_token}"}

    me = raw_client.get("/api/v1/users/me", headers=evil_headers)
    assert me.status_code == 200
    assert me.json()["role"] == "user"

    # Non-admin must be denied access to admin user management & password reset routes
    assert raw_client.get("/api/v1/auth/users", headers=evil_headers).status_code == 403
    assert raw_client.post(
        "/api/v1/auth/users",
        headers=evil_headers,
        json={"username": "escalated", "email": "esc@example.com", "password": "Password123!", "role": "admin"},
    ).status_code == 403
    assert raw_client.patch(
        f"/api/v1/auth/users/{evil_user['id']}/role",
        headers=evil_headers,
        json={"role": "admin"},
    ).status_code == 403
    assert raw_client.post(
        f"/api/v1/auth/users/{evil_user['id']}/reset-password",
        headers=evil_headers,
        json={"new_password": "NewStrongPassword!9"},
    ).status_code == 403

    # Authorized admin can list users, provision an engineer, update role, and reset password
    adm_headers = _admin_headers()
    users_list = raw_client.get("/api/v1/auth/users", headers=adm_headers)
    assert users_list.status_code == 200
    assert any(u["id"] == "test-admin-id" and u["role"] == "admin" for u in users_list.json())
    assert all("password_hash" not in u for u in users_list.json())

    # Admin cannot self-demote accidentally
    self_demote = raw_client.patch(
        "/api/v1/auth/users/test-admin-id/role",
        headers=adm_headers,
        json={"role": "user"},
    )
    assert self_demote.status_code == 400

    # Admin promotes target user to engineer, rejects unknown role
    promote = raw_client.patch(
        f"/api/v1/auth/users/{evil_user['id']}/role",
        headers=adm_headers,
        json={"role": "engineer"},
    )
    assert promote.status_code == 200
    assert promote.json()["role"] == "engineer"

    bad_role = raw_client.patch(
        f"/api/v1/auth/users/{evil_user['id']}/role",
        headers=adm_headers,
        json={"role": "superroot"},
    )
    assert bad_role.status_code == 422

    # Admin resets password cleanly; verify new password works via login
    new_pw = "RotatedAdminReset!88"
    reset_resp = raw_client.post(
        f"/api/v1/auth/users/{evil_user['id']}/reset-password",
        headers=adm_headers,
        json={"new_password": new_pw},
    )
    assert reset_resp.status_code == 200
    relogin = raw_client.post(
        "/api/v1/auth/login",
        data={"username": evil_user["username"], "password": new_pw},
    )
    assert relogin.status_code == 200


def test_4_and_5_invalid_missing_exp_and_expired_jwt_rejected(raw_client: TestClient):
    from jose import jwt

    # Malformed token
    assert raw_client.get("/api/v1/users/me", headers={"Authorization": "Bearer not.a.jwt"}).status_code == 401

    # Token signed with wrong secret
    wrong_sig = jwt.encode({"sub": "test-admin-id", "exp": 9999999999}, "wrong-secret-key-1234567890", algorithm="HS256")
    assert raw_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {wrong_sig}"}).status_code == 401

    # Token missing exp claim must be rejected
    no_exp = jwt.encode({"sub": "test-admin-id"}, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    assert raw_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {no_exp}"}).status_code == 401

    # Expired token must be rejected
    expired = create_access_token("test-admin-id", expires_delta=timedelta(minutes=-5))
    assert raw_client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    # Existing bcrypt hash compatibility preserved
    hashed = hash_password("CompatCheck!42")
    assert verify_password("CompatCheck!42", hashed) is True
    assert verify_password("wrong", hashed) is False
    assert verify_password("any", "corrupted-non-bcrypt") is False


def test_6_resource_ownership_isolation_across_bom_reports_lifecycle_and_risk(raw_client: TestClient, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "LIFECYCLE_PROVIDER", "mock")

    _, tok_a = _register_and_login(raw_client, "owner_a")
    _, tok_b = _register_and_login(raw_client, "intruder_b")
    headers_a = {"Authorization": f"Bearer {tok_a}"}
    headers_b = {"Authorization": f"Bearer {tok_b}"}
    adm_headers = _admin_headers()

    csv_bytes = b"Part Number,Manufacturer,Description,Quantity\nCRCW08050000Z0EA,Vishay,Resistor,2\n"
    up = raw_client.post("/api/v1/bom/upload", headers=headers_a, files={"file": ("owner_a.csv", csv_bytes, "text/csv")})
    assert up.status_code == 201, up.text
    bom_id = up.json()["id"]

    # Owner processes BOM and obtains item id
    proc = raw_client.post(f"/api/v1/bom/{bom_id}/process", headers=headers_a)
    assert proc.status_code == 200
    items_resp = raw_client.get(f"/api/v1/bom/{bom_id}/items", headers=headers_a)
    assert items_resp.status_code == 200
    item_id = items_resp.json()[0]["id"]

    # Intruder User B must NOT access or mutate User A's BOM, items, reports, lifecycle batch, or risk
    assert raw_client.get("/api/v1/bom", headers=headers_b).json() == []
    assert raw_client.get(f"/api/v1/bom/{bom_id}", headers=headers_b).status_code == 404
    assert raw_client.get(f"/api/v1/bom/{bom_id}/items", headers=headers_b).status_code == 404
    assert raw_client.put(
        f"/api/v1/bom/{bom_id}/items/{item_id}",
        headers=headers_b,
        json={"action_taken": "Reject", "notes": "tamper"},
    ).status_code == 404
    assert raw_client.post(f"/api/v1/bom/{bom_id}/process", headers=headers_b).status_code == 404
    assert raw_client.post(f"/api/v1/lifecycle/batch/{bom_id}", headers=headers_b).status_code == 404
    for report_kind in ("availability", "lifecycle", "rohs", "country-of-origin"):
        assert raw_client.get(f"/api/v1/reports/bom/{bom_id}/{report_kind}", headers=headers_b).status_code == 404
    assert raw_client.get(f"/api/v1/risk/bom-item/{item_id}", headers=headers_b).status_code == 404

    # Owner A and Admin can read cleanly
    assert raw_client.get(f"/api/v1/risk/bom-item/{item_id}", headers=headers_a).status_code == 200
    assert raw_client.get(f"/api/v1/reports/bom/{bom_id}/lifecycle", headers=headers_a).status_code == 200
    assert raw_client.get(f"/api/v1/bom/{bom_id}", headers=adm_headers).status_code == 200


def test_7_and_8_unauthorized_mapping_and_alias_verification_blocked(raw_client: TestClient):
    _, tok_eng = _register_and_login(raw_client, "eng_user")
    eng_headers = {"Authorization": f"Bearer {tok_eng}"}
    adm_headers = _admin_headers()

    uid = uuid.uuid4().hex[:8]

    # Authenticated non-admin can propose DRAFT mapping, NOT verify/update/delete it
    create_map = raw_client.post(
        "/api/v1/part-mappings/",
        headers=eng_headers,
        json={
            "internal_part_number": f"IPN-{uid}",
            "manufacturer_part_number": f"MPN-{uid}",
            "mapping_source": "MANUAL_TEST",
            "verification_status": "VERIFIED",
        },
    )
    assert create_map.status_code == 201, create_map.text
    map_id = create_map.json()["id"]
    assert create_map.json()["verification_status"] == "DRAFT"

    assert raw_client.get("/api/v1/part-mappings/", headers=eng_headers).status_code == 200
    assert raw_client.get(f"/api/v1/part-mappings/{map_id}", headers=eng_headers).status_code == 200

    assert raw_client.put(
        f"/api/v1/part-mappings/{map_id}",
        headers=eng_headers,
        json={"manufacturer_part_number": f"TAMPER-{uid}"},
    ).status_code == 403
    assert raw_client.post(
        f"/api/v1/part-mappings/{map_id}/verify",
        headers=eng_headers,
        json={"verification_status": "VERIFIED"},
    ).status_code == 403
    assert raw_client.delete(f"/api/v1/part-mappings/{map_id}", headers=eng_headers).status_code == 403

    # Authenticated non-admin can propose DRAFT alias, NOT verify/reject or convert candidates
    create_alias = raw_client.post(
        "/api/v1/aliases/",
        headers=eng_headers,
        json={
            "requested_manufacturer": f"Vishay-{uid}",
            "requested_mpn": f"REQ-{uid}",
            "returned_manufacturer": f"Vishay-{uid}",
            "returned_mpn": f"RET-{uid}",
            "variant_type": "PACKAGING_VARIANT",
            "evidence": "Packaging tape-and-reel code verified against datasheet.",
            "verification_status": "VERIFIED",
        },
    )
    assert create_alias.status_code == 200, create_alias.text
    alias_id = create_alias.json()["id"]
    assert create_alias.json()["verification_status"] == "DRAFT"

    assert raw_client.put(
        f"/api/v1/aliases/{alias_id}?verification_status=VERIFIED",
        headers=eng_headers,
    ).status_code == 403
    assert raw_client.post(
        f"/api/v1/aliases/candidates/cand-{uid}/convert",
        headers=eng_headers,
        json={"action": "REJECT"},
    ).status_code == 403

    # Admin CAN verify alias and clean up created test mapping
    adm_verify_alias = raw_client.put(
        f"/api/v1/aliases/{alias_id}?verification_status=VERIFIED",
        headers=adm_headers,
    )
    assert adm_verify_alias.status_code == 200
    assert adm_verify_alias.json()["verification_status"] == "VERIFIED"

    adm_del_map = raw_client.delete(f"/api/v1/part-mappings/{map_id}", headers=adm_headers)
    assert adm_del_map.status_code == 204


def test_9_production_config_validation_rejects_weak_secrets_and_wildcard_cors():
    # Development default remains permitted cleanly for local dev/tests
    dev = Settings(_env_file=None, ENVIRONMENT="development", DEBUG=True)
    assert dev.is_production is False
    assert dev.is_using_default_secret() is True

    # Production with placeholder default SECRET_KEY fails
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(_env_file=None, ENVIRONMENT="production", DEBUG=False, SECRET_KEY=INSECURE_DEFAULT_SECRET_KEY)

    # DEBUG=False alone with short/weak secret fails
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(_env_file=None, ENVIRONMENT="development", DEBUG=False, SECRET_KEY="short-secret")

    # Wildcard CORS origin rejected in production
    with pytest.raises(ValidationError, match="Wildcard CORS"):
        Settings(
            _env_file=None,
            ENVIRONMENT="production",
            DEBUG=False,
            SECRET_KEY="x" * 48,
            CORS_ORIGINS='["*"]',
        )

    # Weak JWT algorithm rejected
    with pytest.raises(ValidationError, match="JWT algorithm"):
        Settings(_env_file=None, ENVIRONMENT="production", DEBUG=False, SECRET_KEY="y" * 48, ALGORITHM="none")

    # Valid production configuration succeeds cleanly
    prod = Settings(
        _env_file=None,
        ENVIRONMENT="production",
        DEBUG=False,
        SECRET_KEY="z" * 48,
        CORS_ORIGINS='["https://bom.example.internal"]',
    )
    assert prod.is_production is True
    assert prod.is_using_default_secret() is False


def test_10_digikey_independent_after_nexar_credential_removal(raw_client: TestClient):
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        # Verify key names without exposing or logging any values
        keys = {
            line.split("=", 1)[0].strip()
            for line in env_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#") and "=" in line
        }
        assert "NEXAR_CLIENT_ID" not in keys
        assert "NEXAR_CLIENT_SECRET" not in keys
        assert "LIFECYCLE_PROVIDER" in keys
        assert "DIGIKEY_CLIENT_ID" in keys
        assert "DIGIKEY_CLIENT_SECRET" in keys

    info = raw_client.get("/api/v1/lifecycle/provider/info", headers=_admin_headers())
    assert info.status_code == 200
    payload = info.json()
    assert "nexar" not in payload["available_providers"]
    assert payload["is_nexar_active"] is False
    assert payload["nexar_configured"] is False
    assert payload["metrics"] is None
    assert payload["rate_limit"] is None
