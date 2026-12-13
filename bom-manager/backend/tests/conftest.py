import pytest, os, tempfile, sqlite3, asyncio, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Reuse one temp directory/DB even if imported as both 'conftest' and 'tests.conftest'
TEST_DIR = os.environ.get("_BOM_MANAGER_TEST_DIR") or tempfile.mkdtemp(prefix="bom_test_")
os.environ["_BOM_MANAGER_TEST_DIR"] = TEST_DIR
TEST_DB_PATH = os.environ.get("_BOM_MANAGER_TEST_DB_PATH") or os.path.join(TEST_DIR, "test_bom_manager.db")
os.environ["_BOM_MANAGER_TEST_DB_PATH"] = TEST_DB_PATH
TEST_DATABASE_URL = f"sqlite+aiosqlite:///{TEST_DB_PATH.replace('\\', '/')}"
PROD_DB_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bom_manager.db"))

# Guarantee settings/database modules cannot bind to production bom_manager.db or permit live APIs
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["ENVIRONMENT"] = "test"
os.environ["BLOCK_EXTERNAL_APIS"] = "True"
os.environ["UPLOAD_DIR"] = os.path.join(TEST_DIR, "uploads")

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

from app.config import settings
import app.database as app_database
from app.database import Base, get_db
from app.main import app
from app.models.models import User

# Fail-closed guard for all pytest sessions: guarantees unmocked external HTTP calls
# to DigiKey / Gemini / Nexar are blocked before any socket can open.
settings.BLOCK_EXTERNAL_APIS = True
settings.DATABASE_URL = TEST_DATABASE_URL

sys.modules.setdefault("conftest", sys.modules[__name__])
sys.modules.setdefault("tests.conftest", sys.modules[__name__])

test_engine = create_async_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    echo=False
)

TestSessionLocal = async_sessionmaker(
    test_engine,
    class_=AsyncSession,
    expire_on_commit=False
)

# Force app.database module-level engine/session_maker to point exclusively to isolated test DB
if app_database.engine is not test_engine:
    try:
        asyncio.run(app_database.engine.dispose())
    except Exception:
        pass
app_database.DATABASE_URL = TEST_DATABASE_URL
app_database.engine = test_engine
app_database.async_session_maker = TestSessionLocal

assert os.path.abspath(TEST_DB_PATH) != PROD_DB_PATH, "Test database path cannot equal production DB!"
assert "bom_manager.db" not in str(app_database.engine.url).split("/")[-1].replace("test_bom_manager.db", ""), (
    f"Refusing to run tests against production DB URL: {app_database.engine.url}"
)


async def override_get_db():
    async with TestSessionLocal() as session:
        yield session


@pytest.fixture(autouse=True)
def _enforce_per_test_isolation():
    """Ensure every test starts and ends with isolated DB overrides and blocked external APIs."""
    app.dependency_overrides[get_db] = override_get_db
    settings.BLOCK_EXTERNAL_APIS = True
    try:
        yield
    finally:
        app.dependency_overrides[get_db] = override_get_db
        settings.BLOCK_EXTERNAL_APIS = True

@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    """
    Session-wide fixture that creates a fresh isolated test database with all tables,
    seeds required test users, and overrides get_db across the entire test suite.
    Guarantees active bom_manager.db is NEVER touched by tests.
    """
    async def init_tables():
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        
        async with TestSessionLocal() as session:
            admin = User(id="test-admin-id", username="test_admin", email="admin@test.local", password_hash="mock_hash", role="admin")
            user123 = User(id="test-user-123", username="test_user", email="user@test.local", password_hash="mock_hash", role="user")
            session.add_all([admin, user123])
            await session.commit()

    asyncio.run(init_tables())
    
    # Override FastAPI dependency
    app.dependency_overrides[get_db] = override_get_db

    yield TEST_DB_PATH

    # Teardown
    app.dependency_overrides.pop(get_db, None)
    asyncio.run(test_engine.dispose())
    try:
        if os.path.exists(TEST_DB_PATH):
            os.remove(TEST_DB_PATH)
        if os.path.exists(TEST_DIR):
            os.rmdir(TEST_DIR)
    except Exception:
        pass

@pytest.fixture
def test_db_path(setup_test_database):
    """Provides the path to the isolated test database."""
    return setup_test_database
