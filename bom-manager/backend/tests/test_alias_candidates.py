import pytest
import uuid
from fastapi.testclient import TestClient

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.main import app
from app.api.v1.deps import get_current_user
from app.models.models import User, AliasReviewCandidate

async def override_get_current_user():
    return User(
        id="test-admin-id",
        username="admin",
        email="admin@example.com",
        is_active=True,
        role="admin"
    )

client = TestClient(app)


@pytest.fixture(autouse=True)
def _override_auth_user():
    previous = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = override_get_current_user
    try:
        yield
    finally:
        if previous is not None:
            app.dependency_overrides[get_current_user] = previous
        else:
            app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def unique_candidate(test_db_path):
    # Insert directly into isolated test database
    import sqlite3
    uid = uuid.uuid4().hex[:8]
    conn = sqlite3.connect(test_db_path)
    c_id = f"cand-{uid}"
    conn.execute(f"""
        INSERT INTO alias_review_candidates 
        (id, requested_manufacturer, requested_mpn, returned_manufacturer, returned_mpn, proposed_variant_type, provider, evidence, review_status, created_at)
        VALUES 
        ('{c_id}', 'KEMET', 'T491_{uid}', 'YAGEO', 'T491_{uid}', 'MANUFACTURER_NORMALIZATION', 'nexar', 'evidence', 'PENDING', CURRENT_TIMESTAMP)
    """)
    conn.commit()
    conn.close()
    yield c_id
    
@pytest.fixture
def qual_candidate(test_db_path):
    import sqlite3
    uid = uuid.uuid4().hex[:8]
    conn = sqlite3.connect(test_db_path)
    c_id = f"cand-qual-{uid}"
    conn.execute(f"""
        INSERT INTO alias_review_candidates 
        (id, requested_manufacturer, requested_mpn, returned_manufacturer, returned_mpn, proposed_variant_type, provider, evidence, review_status, created_at)
        VALUES 
        ('{c_id}', 'TI', 'LM124_{uid}', 'TI', 'LM124_{uid}QMLV', 'QUALIFICATION_VARIANT', 'nexar', 'evidence', 'PENDING', CURRENT_TIMESTAMP)
    """)
    conn.commit()
    conn.close()
    yield c_id

def test_list_candidates(unique_candidate):
    response = client.get("/api/v1/aliases/candidates")
    assert response.status_code == 200
    data = response.json()
    assert len(data) >= 1
    assert any(c["id"] == unique_candidate for c in data)

def test_convert_candidate(unique_candidate):
    response = client.post(
        f"/api/v1/aliases/candidates/{unique_candidate}/convert",
        json={"action": "CONVERT"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["verification_status"] == "DRAFT"
    
def test_reject_candidate(unique_candidate, test_db_path):
    # insert another candidate
    import sqlite3, uuid
    uid = uuid.uuid4().hex[:8]
    conn = sqlite3.connect(test_db_path)
    c_id = f"cand-{uid}"
    conn.execute(f"""
        INSERT INTO alias_review_candidates 
        (id, requested_manufacturer, requested_mpn, returned_manufacturer, returned_mpn, proposed_variant_type, provider, evidence, review_status, created_at)
        VALUES 
        ('{c_id}', 'Vishay', 'D553_{uid}', 'Vishay', 'D553_{uid}S3', 'PACKAGING_VARIANT', 'nexar', 'evidence', 'PENDING', CURRENT_TIMESTAMP)
    """)
    conn.commit()
    conn.close()
    
    response = client.post(
        f"/api/v1/aliases/candidates/{c_id}/convert",
        json={"action": "REJECT"}
    )
    assert response.status_code == 200
    
def test_qual_candidate_rejected(qual_candidate):
    response = client.post(
        f"/api/v1/aliases/candidates/{qual_candidate}/convert",
        json={"action": "CONVERT"}
    )
    assert response.status_code == 400
    assert "Qualification variants require separate manual engineering review" in response.json()["detail"]

def test_duplicate_alias(unique_candidate):
    # already converted in test_convert_candidate, wait they run in isolation but unique_candidate fixture is yield?
    # Actually unique_candidate fixture runs per test.
    response1 = client.post(
        f"/api/v1/aliases/candidates/{unique_candidate}/convert",
        json={"action": "CONVERT"}
    )
    assert response1.status_code == 200
    
    # Try converting it again (it's no longer pending)
    response2 = client.post(
        f"/api/v1/aliases/candidates/{unique_candidate}/convert",
        json={"action": "CONVERT"}
    )
    assert response2.status_code == 400
    assert "Candidate is not PENDING" in response2.json()["detail"]

