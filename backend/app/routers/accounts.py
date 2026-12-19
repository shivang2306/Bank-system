from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query

from ..auth import Identity, get_identity, require_admin
from ..db import get_connection
from ..errors import ApiError
from ..schemas import AccountCreate, AccountOut, Statement
from ..timeutil import as_utc

router = APIRouter(prefix="/accounts", tags=["accounts"])

_SELECT = """
    SELECT a.account_id, a.account_number, a.customer_id, c.full_name AS customer_name,
           a.balance, a.created_at
      FROM accounts a
      JOIN customers c ON c.customer_id = a.customer_id
"""

_STATEMENT_SQL = """
    SELECT
        t.transaction_id,
        t.created_at,
        CASE WHEN t.sender_account_id = %(acc)s THEN 'DEBIT' ELSE 'CREDIT' END AS direction,
        CASE WHEN t.sender_account_id = %(acc)s
             THEN t.receiver_account_id ELSE t.sender_account_id END AS counterparty_account_id,
        cp.account_number AS counterparty_account_number,
        c.full_name AS counterparty_name,
        t.amount,
        t.status,
        t.failure_reason
    FROM transactions t
    JOIN accounts cp
      ON cp.account_id = CASE WHEN t.sender_account_id = %(acc)s
                              THEN t.receiver_account_id ELSE t.sender_account_id END
    JOIN customers c ON c.customer_id = cp.customer_id
    WHERE (t.sender_account_id = %(acc)s OR t.receiver_account_id = %(acc)s)
      AND (%(from_ts)s::timestamptz IS NULL OR t.created_at >= %(from_ts)s::timestamptz)
      AND (%(to_ts)s::timestamptz   IS NULL OR t.created_at <  %(to_ts)s::timestamptz)
    ORDER BY t.created_at, t.transaction_id
"""


def fetch_account(conn, account_id: int, customer_id: int | None = None):
    row = conn.execute(
        _SELECT + " WHERE a.account_id = %s AND (%s::bigint IS NULL OR a.customer_id = %s)",
        (account_id, customer_id, customer_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, "account_not_found", f"Account {account_id} does not exist")
    return row


@router.get("", response_model=list[AccountOut])
def list_accounts(
    customer_id: int | None = Query(default=None, ge=1),
    identity: Identity = Depends(get_identity),
):
    if identity.role == "customer":
        if identity.customer_id is None:
            raise ApiError(404, "not_found", "Not found")
        if customer_id is not None and customer_id != identity.customer_id:
            raise ApiError(404, "customer_not_found", f"Customer {customer_id} does not exist")
        customer_id = identity.customer_id
    with get_connection() as conn:
        if customer_id is None:
            return conn.execute(_SELECT + " ORDER BY a.account_id").fetchall()
        return conn.execute(
            _SELECT + " WHERE a.customer_id = %s ORDER BY a.account_id", (customer_id,)
        ).fetchall()


@router.post("", response_model=AccountOut, status_code=201)
def create_account(body: AccountCreate, _: Identity = Depends(require_admin)):
    with get_connection() as conn:
        exists = conn.execute(
            "SELECT 1 FROM customers WHERE customer_id = %s", (body.customer_id,)
        ).fetchone()
        if exists is None:
            raise ApiError(404, "customer_not_found", f"Customer {body.customer_id} does not exist")

        if body.account_number:
            number, generate = body.account_number.strip(), False
        else:
            number, generate = None, True

        row = conn.execute(
            "INSERT INTO accounts (account_number, customer_id, balance) "
            "VALUES (COALESCE(%s, 'PENDING-' || gen_random_uuid()::text), %s, %s) "
            "RETURNING account_id",
            (number, body.customer_id, body.initial_balance),
        ).fetchone()
        account_id = row["account_id"]
        if generate:
            conn.execute(
                "UPDATE accounts SET account_number = 'ACC' || lpad(account_id::text, 8, '0') "
                "WHERE account_id = %s",
                (account_id,),
            )
        return fetch_account(conn, account_id)


@router.get("/{account_id}", response_model=AccountOut)
def get_account(account_id: int, identity: Identity = Depends(get_identity)):
    with get_connection() as conn:
        owner_id = identity.customer_id if identity.role == "customer" else None
        if identity.role == "customer" and owner_id is None:
            raise ApiError(404, "not_found", "Not found")
        return fetch_account(conn, account_id, owner_id)


@router.get("/{account_id}/statement", response_model=Statement, response_model_by_alias=True)
def get_statement(
    account_id: int,
    from_ts: datetime | None = Query(default=None, alias="from", description="Inclusive"),
    to_ts: datetime | None = Query(default=None, alias="to", description="Exclusive"),
    identity: Identity = Depends(get_identity),
):
    from_ts, to_ts = as_utc(from_ts), as_utc(to_ts)
    if from_ts and to_ts and from_ts > to_ts:
        raise ApiError(422, "validation_error", "'from' must not be after 'to'")
    with get_connection() as conn:
        owner_id = identity.customer_id if identity.role == "customer" else None
        if identity.role == "customer" and owner_id is None:
            raise ApiError(404, "not_found", "Not found")
        account = fetch_account(conn, account_id, owner_id)
        entries = conn.execute(
            _STATEMENT_SQL, {"acc": account_id, "from_ts": from_ts, "to_ts": to_ts}
        ).fetchall()
    return {"account": account, "from_": from_ts, "to": to_ts, "entries": entries}
