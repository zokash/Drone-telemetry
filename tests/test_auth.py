from datetime import datetime, timedelta, timezone

import jwt
import psycopg

from app.config import settings

ACCOUNT = {"username": "kashish", "password": "correct-horse"}


def test_password_is_stored_as_a_hash(client, new_user):
    new_user("kashish")
    with psycopg.connect(settings.database_url) as conn:
        stored = conn.execute("SELECT password_hash FROM users").fetchone()[0]
    assert stored.startswith("$argon2")
    assert "correct-horse" not in stored


def test_wrong_password_and_unknown_user_look_the_same(client, new_user):
    new_user("kashish")
    wrong = client.post("/auth/login", data={**ACCOUNT, "password": "wrong-pass"})
    unknown = client.post("/auth/login", data={**ACCOUNT, "username": "nobody"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_username_must_be_unique(client, new_user):
    new_user("kashish")
    assert client.post("/auth/register", json=ACCOUNT).status_code == 409


def test_protected_route_needs_a_valid_token(client, new_user):
    good = new_user("kashish")
    assert client.get("/auth/me", headers=good).json()["username"] == "kashish"
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_expired_and_forged_tokens_are_rejected(client, new_user):
    user_id = client.get("/auth/me", headers=new_user("kashish")).json()["id"]
    now = datetime.now(timezone.utc)
    expired = jwt.encode({"sub": str(user_id), "exp": now - timedelta(seconds=1)},
                         settings.jwt_secret, algorithm="HS256")
    forged = jwt.encode({"sub": str(user_id), "exp": now + timedelta(hours=1)},
                        "some-other-secret-that-is-32-chars-long", algorithm="HS256")
    unsigned = jwt.encode({"sub": str(user_id), "exp": now + timedelta(hours=1)},
                          None, algorithm="none")
    for token in (expired, forged, unsigned):
        reply = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert reply.status_code == 401
