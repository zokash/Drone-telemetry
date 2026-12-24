"""Tests run against a real Postgres, in a separate database that is wiped each time."""

import os
import tempfile

import psycopg
import pytest

TEST_DB = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/telemetry_test"
)
# Tests delete every row, so refuse anything that doesn't look like a test database.
_name = psycopg.conninfo.conninfo_to_dict(TEST_DB)["dbname"]
assert _name.endswith("_test"), "The test database's name must end in _test"

# Must be set before the app is imported, because settings are read on import.
os.environ["DATABASE_URL"] = TEST_DB
os.environ["JWT_SECRET"] = "test-secret-that-is-at-least-32-chars"
os.environ["BATCH_SECONDS"] = "0.2"
os.environ["LOST_AFTER_SECONDS"] = "0.5"
os.environ["CRASH_LOG_DIR"] = tempfile.mkdtemp()

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    admin = psycopg.conninfo.make_conninfo(TEST_DB, dbname="postgres")
    with psycopg.connect(admin, autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (_name,)).fetchone():
            conn.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(_name)))


@pytest.fixture(scope="session")
def client(database):
    with TestClient(app) as test_client:  # "with" runs startup and shutdown
        yield test_client


@pytest.fixture(autouse=True)
def clean_tables(client):
    with psycopg.connect(TEST_DB) as conn:
        conn.execute("TRUNCATE users, drones, readings")


@pytest.fixture
def new_user(client):
    """Call it to get the login header of a new user."""

    def make(username):
        account = {"username": username, "password": "correct-horse"}
        assert client.post("/auth/register", json=account).status_code == 201
        token = client.post("/auth/login", data=account).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    return make
