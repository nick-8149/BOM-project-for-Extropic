import pytest, sqlite3, os
from fastapi.testclient import TestClient

from app.main import app
from app.api.v1.deps import get_current_user
from app.models.models import User

PROD_DB_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bom_manager.db"))

client = TestClient(app)


@pytest.fixture
def isolated_auth_user():
    async def _override_user():
        return User(id="test-admin-id", username="test_admin", role="admin", is_active=True)

    previous = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = _override_user
    try:
        yield
    finally:
        if previous is not None:
            app.dependency_overrides[get_current_user] = previous
        else:
            app.dependency_overrides.pop(get_current_user, None)


def test_active_db_is_never_modified_by_tests(test_db_path, isolated_auth_user):
    """
    Regression test confirming that test requests through TestClient(app)
    operate exclusively on the isolated test database and cannot modify the active bom_manager.db.
    """
    assert os.path.exists(PROD_DB_PATH), f"Active DB not found at {PROD_DB_PATH}"
    
    # 1. Record pre-test counts on active DB
    prod_conn = sqlite3.connect(PROD_DB_PATH)
    prod_c = prod_conn.cursor()
    prod_c.execute("SELECT count(*) FROM audit_logs")
    pre_audit_cnt = prod_c.fetchone()[0]
    prod_c.execute("SELECT count(*) FROM alias_review_candidates")
    pre_arc_cnt = prod_c.fetchone()[0]
    prod_c.execute("SELECT count(*) FROM part_number_aliases")
    pre_alias_cnt = prod_c.fetchone()[0]
    prod_conn.close()

    # 2. Execute write operations via API client
    resp = client.post(
        "/api/v1/aliases/",
        json={
            "requested_manufacturer": "IsolationTestMfr",
            "requested_mpn": "ISOLATION-PART-1",
            "returned_manufacturer": "IsolationTestMfr",
            "returned_mpn": "ISOLATION-PART-1-PKG",
            "variant_type": "PACKAGING_VARIANT",
            "evidence": "Testing strict test-database isolation",
            "verification_status": "DRAFT"
        }
    )
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    # 3. Verify that the record was written to the isolated test DB
    test_conn = sqlite3.connect(test_db_path)
    test_c = test_conn.cursor()
    test_c.execute("SELECT count(*) FROM part_number_aliases WHERE requested_mpn = 'ISOLATION-PART-1'")
    assert test_c.fetchone()[0] == 1, "New alias was not found in test database"
    test_conn.close()

    # 4. Verify that the active production DB was completely UNTOUCHED
    prod_conn = sqlite3.connect(PROD_DB_PATH)
    prod_c = prod_conn.cursor()
    prod_c.execute("SELECT count(*) FROM audit_logs")
    post_audit_cnt = prod_c.fetchone()[0]
    prod_c.execute("SELECT count(*) FROM alias_review_candidates")
    post_arc_cnt = prod_c.fetchone()[0]
    prod_c.execute("SELECT count(*) FROM part_number_aliases")
    post_alias_cnt = prod_c.fetchone()[0]
    prod_c.execute("SELECT count(*) FROM part_number_aliases WHERE requested_mpn = 'ISOLATION-PART-1'")
    polluted_cnt = prod_c.fetchone()[0]
    prod_conn.close()

    assert post_audit_cnt == pre_audit_cnt, "Active audit_logs table was modified by test!"
    assert post_arc_cnt == pre_arc_cnt, "Active alias_review_candidates table was modified by test!"
    assert post_alias_cnt == pre_alias_cnt, "Active part_number_aliases table was modified by test!"
    assert polluted_cnt == 0, "Test data leaked into active project database!"
