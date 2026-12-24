"""Register, log in, and work out who is making a request."""

from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from psycopg.errors import UniqueViolation
from pwdlib import PasswordHash

from app.config import settings
from app.db import pool
from app.models import Token, UserCreate, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

password_hash = PasswordHash.recommended()  # Argon2, with a random salt per password
# Checked when the username doesn't exist, so both kinds of failed login take
# about the same time and don't reveal which usernames are real.
DUMMY_HASH = password_hash.hash("not-a-real-password")


def create_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=settings.token_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm="HS256")


def user_from_token(token: str) -> dict | None:
    """Return the user a token belongs to, or None if the token is no good."""
    try:
        # decode() checks the signature and the expiry. Fixing the algorithm
        # here means the token itself can't choose a weaker one.
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
        user_id = int(claims["sub"])
    except (jwt.InvalidTokenError, ValueError):
        return None
    with pool.connection() as conn:
        return conn.execute(
            "SELECT id, username FROM users WHERE id = %s", (user_id,)
        ).fetchone()


def get_current_user(token: Annotated[str, Depends(oauth2_scheme)]) -> dict:
    """Dependency that protects a route: no valid token, no access."""
    user = user_from_token(token)
    if user is None:
        raise HTTPException(
            401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"}
        )
    return user


CurrentUser = Annotated[dict, Depends(get_current_user)]


@router.post("/register", status_code=201, response_model=UserOut)
def register(body: UserCreate):
    hashed = password_hash.hash(body.password)
    try:
        with pool.connection() as conn:
            return conn.execute(
                "INSERT INTO users (username, password_hash) VALUES (%s, %s) "
                "RETURNING id, username",
                (body.username, hashed),
            ).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "Username already taken")


@router.post("/login", response_model=Token)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()]):
    # A NUL byte can't be stored in Postgres text, so no user can have one.
    username = form.username.replace("\x00", "")
    with pool.connection() as conn:
        user = conn.execute(
            "SELECT id, password_hash FROM users WHERE username = %s", (username,)
        ).fetchone()
    stored_hash = user["password_hash"] if user else DUMMY_HASH
    password_ok = password_hash.verify(form.password, stored_hash)
    if user is None or not password_ok:
        raise HTTPException(
            401, "Wrong username or password", headers={"WWW-Authenticate": "Bearer"}
        )
    return Token(access_token=create_token(user["id"]))


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser):
    return user
