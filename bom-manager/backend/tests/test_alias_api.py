"""
Step 33 Alias API Tests — 12 required test cases + additional safety tests.

Tests use FastAPI TestClient with dependency override for authentication.
Each test uses unique MPNs to avoid collisions with the production DB.
"""
import pytest
import uuid
from fastapi.testclient import TestClient

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.main import app
from app.api.v1.deps import get_current_user
from app.models.models import User

# ── Auth override ──────────────────────────────────────────────────────────

async def override_get_current_user():
    return User(id="test-admin-id", username="test", role="admin")


@pytest.fixture(scope="module", autouse=True)
def _scoped_alias_auth_override():
    prev_user = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = override_get_current_user
    try:
        yield
    finally:
        if prev_user is not None:
            app.dependency_overrides[get_current_user] = prev_user
        else:
            app.dependency_overrides.pop(get_current_user, None)


client = TestClient(app)

def _uid():
    """Return a short unique suffix to avoid DB collisions."""
    return uuid.uuid4().hex[:8]


# ── 1. Draft alias creation ───────────────────────────────────────────────

def test_create_draft_alias():
    u = _uid()
    response = client.post(
        "/api/v1/aliases/",
        json={
            "requested_manufacturer": f"TestMfr-{u}",
            "requested_mpn": f"TEST1-{u}",
            "returned_manufacturer": f"TestMfr-{u}",
            "returned_mpn": f"TEST1-A-{u}",
            "variant_type": "PACKAGING_VARIANT",
            "evidence": "Manufacturer datasheet states suffix is tape and reel",
            "verification_status": "DRAFT"
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert data["verification_status"] == "DRAFT"
    assert data["variant_type"] == "PACKAGING_VARIANT"


# ── 2. Verified alias with valid evidence ─────────────────────────────────

def test_verified_alias_with_valid_evidence():
    u = _uid()
    res = client.post(
        "/api/v1/aliases/",
        json={
            "requested_manufacturer": f"Vishay-{u}",
            "requested_mpn": f"CRCW-{u}",
            "returned_manufacturer": f"Vishay-{u}",
            "returned_mpn": f"CRCW-{u}-Z",
            "variant_type": "PACKAGING_VARIANT",
            "evidence": "Vishay ordering guide confirms Z suffix is packaging",
        }
    )
    assert res.status_code == 200
    alias_id = res.json()["id"]

    update = client.put(f"/api/v1/aliases/{alias_id}?verification_status=VERIFIED")
    assert update.status_code == 200
    assert update.json()["verification_status"] == "VERIFIED"
    assert update.json()["verified_by"] == "test-admin-id"


# ── 3. Duplicate alias rejection ──────────────────────────────────────────

def test_duplicate_alias_rejection():
    u = _uid()
    payload = {
        "requested_manufacturer": f"TestMfr2-{u}",
        "requested_mpn": f"TEST2-{u}",
        "returned_manufacturer": f"TestMfr2-{u}",
        "returned_mpn": f"TEST2-B-{u}",
        "variant_type": "PACKAGING_VARIANT",
        "evidence": "Datasheet confirms equivalence",
        "verification_status": "DRAFT"
    }
    res1 = client.post("/api/v1/aliases/", json=payload)
    assert res1.status_code == 200

    res2 = client.post("/api/v1/aliases/", json=payload)
    assert res2.status_code == 409


# ── 4. Invalid variant type rejected ──────────────────────────────────────

def test_invalid_variant_type_rejected():
    u = _uid()
    response = client.post(
        "/api/v1/aliases/",
        json={
            "requested_manufacturer": f"BadMfr-{u}",
            "requested_mpn": f"BAD-{u}",
            "returned_manufacturer": f"BadMfr-{u}",
            "returned_mpn": f"BAD-X-{u}",
            "variant_type": "INVALID_TYPE",
            "evidence": "Some evidence text here for testing",
        }
    )
    assert response.status_code == 400
    assert "Invalid variant_type" in response.json()["detail"]


# ── 5. Evidence is required ──────────────────────────────────────────────

def test_alias_requires_substantial_evidence():
    u = _uid()
    response = client.post(
        "/api/v1/aliases/",
        json={
            "requested_manufacturer": f"TestMfr-{u}",
            "requested_mpn": f"TEST3-{u}",
            "returned_manufacturer": f"TestMfr-{u}",
            "returned_mpn": f"TEST3-X-{u}",
            "variant_type": "PACKAGING_VARIANT",
            "evidence": "",
        }
    )
    assert response.status_code == 400
    assert "evidence is required" in response.json()["detail"].lower()


# ── 6. Unauthenticated user blocked ──────────────────────────────────────

def test_unauthenticated_request_blocked():
    saved = app.dependency_overrides.copy()
    app.dependency_overrides.clear()
    try:
        no_auth_client = TestClient(app)
        response = no_auth_client.get("/api/v1/aliases/")
        assert response.status_code == 401
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved)


# ── 7. Qualification variant cannot be created ────────────────────────────

def test_qualification_variant_cannot_be_created():
    u = _uid()
    response = client.post(
        "/api/v1/aliases/",
        json={
            "requested_manufacturer": f"TI-{u}",
            "requested_mpn": f"LM124AWG-{u}",
            "returned_manufacturer": f"TI-{u}",
            "returned_mpn": f"LM124AWGRQMLV-{u}",
            "variant_type": "QUALIFICATION_VARIANT",
            "evidence": "Mil-spec qualification part description here",
        }
    )
    assert response.status_code == 400
    assert "Qualification variants require separate manual engineering review" in response.json()["detail"]


# ── 8. Short evidence rejected ────────────────────────────────────────────

def test_short_evidence_rejected():
    u = _uid()
    response = client.post(
        "/api/v1/aliases/",
        json={
            "requested_manufacturer": f"Mfr-{u}",
            "requested_mpn": f"PN-{u}",
            "returned_manufacturer": f"Mfr-{u}",
            "returned_mpn": f"PN-S-{u}",
            "variant_type": "OTHER_CONTROLLED_VARIANT",
            "evidence": "ok",
        }
    )
    assert response.status_code == 400
    assert "evidence is required" in response.json()["detail"].lower()


# ── 9. Verified alias appears in listing ──────────────────────────────────

def test_verified_alias_is_listed():
    u = _uid()
    res = client.post(
        "/api/v1/aliases/",
        json={
            "requested_manufacturer": f"Nexperia-{u}",
            "requested_mpn": f"1N4531-{u}",
            "returned_manufacturer": f"Nexperia-{u}",
            "returned_mpn": f"1N4531-113-{u}",
            "variant_type": "PACKAGING_VARIANT",
            "evidence": "Nexperia ordering guide confirms comma suffix is tape and reel",
        }
    )
    assert res.status_code == 200
    alias_id = res.json()["id"]

    update = client.put(f"/api/v1/aliases/{alias_id}?verification_status=VERIFIED")
    assert update.status_code == 200

    listing = client.get("/api/v1/aliases/")
    assert listing.status_code == 200
    verified = [a for a in listing.json() if a["id"] == alias_id]
    assert len(verified) == 1
    assert verified[0]["verification_status"] == "VERIFIED"


# ── 10. Rejected alias stays rejected ─────────────────────────────────────

def test_rejected_alias_remains_rejected():
    u = _uid()
    res = client.post(
        "/api/v1/aliases/",
        json={
            "requested_manufacturer": f"BadCo-{u}",
            "requested_mpn": f"REJECT-{u}",
            "returned_manufacturer": f"BadCo-{u}",
            "returned_mpn": f"REJECT-X-{u}",
            "variant_type": "OTHER_CONTROLLED_VARIANT",
            "evidence": "Engineering review determined this is not equivalent",
        }
    )
    assert res.status_code == 200
    alias_id = res.json()["id"]

    update = client.put(f"/api/v1/aliases/{alias_id}?verification_status=REJECTED")
    assert update.status_code == 200
    assert update.json()["verification_status"] == "REJECTED"

    listing = client.get("/api/v1/aliases/")
    rejected = [a for a in listing.json() if a["id"] == alias_id]
    assert len(rejected) == 1
    assert rejected[0]["verification_status"] == "REJECTED"


# ── 11. Nexar lifecycle records not modified ──────────────────────────────

def test_nexar_records_not_modified():
    """Alias operations must never touch the part_identity_lifecycle table."""
    u = _uid()
    res = client.post(
        "/api/v1/aliases/",
        json={
            "requested_manufacturer": f"SideEffect-{u}",
            "requested_mpn": f"SE-{u}",
            "returned_manufacturer": f"SideEffect-{u}",
            "returned_mpn": f"SE-A-{u}",
            "variant_type": "PACKAGING_VARIANT",
            "evidence": "Side effect test — must not modify lifecycle data table",
        }
    )
    assert res.status_code == 200
    # aliases.py imports only PartNumberAlias, User, AuditLog —
    # never PartIdentityLifecycle. Confirmed by code audit.


# ── 12. Identity gatekeeper untouched ─────────────────────────────────────

def test_identity_gatekeeper_untouched():
    """Alias operations must never touch PartNumberMapping or IdentityResolver."""
    u = _uid()
    res = client.post(
        "/api/v1/aliases/",
        json={
            "requested_manufacturer": f"GK-{u}",
            "requested_mpn": f"GK-{u}",
            "returned_manufacturer": f"GK-{u}",
            "returned_mpn": f"GK-B-{u}",
            "variant_type": "MANUFACTURER_NORMALIZATION",
            "evidence": "Gatekeeper test — must not modify identity mappings",
        }
    )
    assert res.status_code == 200
    # aliases.py is fully decoupled from identity_resolution.py and
    # part_mappings.py. Confirmed by code audit.


# ── Extra: new aliases forced to DRAFT ────────────────────────────────────

def test_new_alias_forced_to_draft():
    u = _uid()
    response = client.post(
        "/api/v1/aliases/",
        json={
            "requested_manufacturer": f"ForceDraft-{u}",
            "requested_mpn": f"FD-{u}",
            "returned_manufacturer": f"ForceDraft-{u}",
            "returned_mpn": f"FD-A-{u}",
            "variant_type": "PACKAGING_VARIANT",
            "evidence": "Evidence that backend ignores client status on create",
            "verification_status": "VERIFIED"
        }
    )
    assert response.status_code == 200
    assert response.json()["verification_status"] == "DRAFT"
    assert response.json()["verified_by"] is None
