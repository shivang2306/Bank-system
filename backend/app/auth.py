from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from typing import Literal

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, Field
import psycopg

from .config import REPO_ROOT, settings
from .db import get_connection
from .security import verify_password

router = APIRouter(prefix="/auth", tags=["auth"])
SESSION_TTL_SECONDS = 60 * 60
AUTH_MIGRATION_LOCK_ID = 719284501
_AUTH_SCHEMA = (REPO_ROOT / "db" / "05_auth.sql").read_text(encoding="utf-8")


@dataclass(frozen=True)
class Identity:
    role: Literal["customer", "admin"]
    customer_id: int | None = None


class LoginRequest(BaseModel):
    role: Literal["customer", "admin"]
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=128)


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def ensure_auth_schema(conn: psycopg.Connection) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (AUTH_MIGRATION_LOCK_ID,))
    conn.execute(_AUTH_SCHEMA)


def get_identity(session: str | None = Cookie(default=None)) -> Identity:
    if not session:
        raise HTTPException(status_code=401, detail="Please log in")
    with get_connection() as conn:
        row = conn.execute(
            "SELECT role, customer_id FROM sessions "
            "WHERE token_hash = %s AND expires_at > now()",
            (_token_digest(session),),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="Please log in")
    return Identity(role=row["role"], customer_id=row["customer_id"])


def require_admin(identity: Identity = Depends(get_identity)) -> Identity:
    if identity.role != "admin":
        raise HTTPException(status_code=404, detail="Not found")
    return identity


def _set_session(response: Response, token: str) -> None:
    response.set_cookie(
        "session",
        token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


def login(body: LoginRequest, response: Response) -> dict[str, str]:
    customer_id: int | None = None
    if body.role == "admin":
        configured_email = settings.admin_email
        configured_password = settings.admin_password
        if not configured_email or not configured_password:
            raise HTTPException(status_code=404, detail="Not found")
        valid = hmac.compare_digest(
            body.email.strip().lower().encode(),
            configured_email.strip().lower().encode(),
        )
        valid = hmac.compare_digest(body.password.encode(), configured_password.encode()) and valid
        if not valid:
            raise HTTPException(status_code=401, detail="Invalid email or password")
    else:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT c.customer_id, cr.password_hash "
                "FROM customers c JOIN credentials cr USING (customer_id) "
                "WHERE lower(c.email) = %s",
                (body.email.strip().lower(),),
            ).fetchone()
        if row is None or not verify_password(body.password, row["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email or password")
        customer_id = row["customer_id"]

    token = secrets.token_urlsafe(32)
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO sessions (token_hash, role, customer_id, expires_at) "
            "VALUES (%s, %s, %s, now() + (%s * interval '1 second'))",
            (_token_digest(token), body.role, customer_id, SESSION_TTL_SECONDS),
        )
        conn.execute("DELETE FROM sessions WHERE expires_at <= now()")
    _set_session(response, token)
    return {"role": body.role}


def logout(response: Response, session: str | None = Cookie(default=None)) -> dict[str, bool]:
    if session:
        with get_connection() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = %s", (_token_digest(session),))
    response.delete_cookie(
        "session",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )
    return {"ok": True}


@router.post("/login")
def login_route(body: LoginRequest, response: Response) -> dict[str, str]:
    return login(body, response)


@router.post("/logout")
def logout_route(response: Response, session: str | None = Cookie(default=None)) -> dict[str, bool]:
    return logout(response, session)


@router.get("/me")
def me(identity: Identity = Depends(get_identity)) -> dict:
    if identity.role == "admin":
        return {"role": "admin"}
    with get_connection() as conn:
        customer = conn.execute(
            "SELECT customer_id, full_name, email FROM customers WHERE customer_id = %s",
            (identity.customer_id,),
        ).fetchone()
        accounts = conn.execute(
            "SELECT account_id, account_number, balance FROM accounts "
            "WHERE customer_id = %s ORDER BY account_id",
            (identity.customer_id,),
        ).fetchall()
    if customer is None:
        raise HTTPException(status_code=401, detail="Please log in")
    return {"role": "customer", **customer, "accounts": accounts}
