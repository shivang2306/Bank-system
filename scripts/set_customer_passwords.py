"""Set one password for all existing customers without resetting database data."""
from __future__ import annotations

import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import psycopg  # noqa: E402

from app.auth import ensure_auth_schema  # noqa: E402
from app.config import settings  # noqa: E402
from app.security import hash_password  # noqa: E402


def _password() -> str:
    password = settings.customer_password
    if password is None:
        password = getpass.getpass("Password to set for all customers (min 12 characters): ")
        confirmation = getpass.getpass("Confirm password: ")
        if password != confirmation:
            raise ValueError("Passwords do not match")
    if len(password) < 12:
        raise ValueError("Customer password must be at least 12 characters")
    return password


def main() -> int:
    try:
        password_hash = hash_password(_password())
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2

    try:
        with psycopg.connect(settings.database_url, connect_timeout=10) as conn:
            ensure_auth_schema(conn)
            result = conn.execute(
                "INSERT INTO credentials (customer_id, password_hash) "
                "SELECT customer_id, %s FROM customers "
                "ON CONFLICT (customer_id) DO UPDATE "
                "SET password_hash = EXCLUDED.password_hash",
                (password_hash,),
            )
    except psycopg.Error as exc:
        print(f"Could not update customer credentials: {exc}", file=sys.stderr)
        return 2

    print(f"Set password for {result.rowcount} customers.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
