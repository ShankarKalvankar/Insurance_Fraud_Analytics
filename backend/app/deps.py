"""FastAPI dependencies: per-request DuckDB connection, SQLite session, current user."""

import hmac
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import get_settings
from .db import duck, sqlite_session

bearer = HTTPBearer(auto_error=False)


def get_duck():
    s = get_settings()
    if not s.duckdb_path.exists():
        raise HTTPException(503, "Database not built. Run: python backend/scripts/ingest.py")
    con = duck(read_only=True)
    try:
        yield con
    finally:
        con.close()


def get_session():
    with sqlite_session() as s:
        yield s


def make_token(username: str) -> str:
    s = get_settings()
    exp = datetime.now(UTC) + timedelta(hours=s.jwt_hours)
    return jwt.encode({"sub": username, "exp": exp}, s.jwt_secret, algorithm="HS256")


def check_credentials(username: str, password: str) -> bool:
    s = get_settings()
    ok_u = hmac.compare_digest(username.encode(), s.analyst_username.encode())
    ok_p = hmac.compare_digest(password.encode(), s.analyst_password.encode())
    return ok_u and ok_p


SESSION_COOKIE = "fraud_session"


def current_user(request: Request, cred: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    """The Bearer token, or else the sign-in cookie (so a page refresh keeps you signed in)."""
    token = cred.credentials if cred is not None else request.cookies.get(SESSION_COOKIE)
    if token is None:
        raise HTTPException(401, "Missing bearer token")
    try:
        return jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])["sub"]
    except jwt.PyJWTError as e:
        raise HTTPException(401, "Invalid or expired token") from e
