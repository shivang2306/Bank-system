from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query

from ..auth import Identity, get_identity
from ..db import get_connection
from ..errors import ApiError
from ..schemas import TransactionOut, TransferRequest, TransferResponse
from ..timeutil import as_utc
from ..services.transfer_broken import transfer_broken
from ..services.transfer_fixed import transfer_fixed

router = APIRouter(tags=["transfers"])

_HISTORY_SQL = """
    SELECT
        t.transaction_id, t.created_at, t.status, t.amount, t.failure_reason,
        sa.account_number AS sender_account_number, sc.full_name AS sender_name,
        ra.account_number AS receiver_account_number, rc.full_name AS receiver_name
    FROM transactions t
    JOIN accounts sa ON sa.account_id = t.sender_account_id
    JOIN customers sc ON sc.customer_id = sa.customer_id
    JOIN accounts ra ON ra.account_id = t.receiver_account_id
    JOIN customers rc ON rc.customer_id = ra.customer_id
    WHERE (%(customer_id)s::bigint IS NULL OR EXISTS (
              SELECT 1 FROM accounts own
              WHERE own.customer_id = %(customer_id)s
                AND own.account_id IN (t.sender_account_id, t.receiver_account_id)
          ))
      AND (%(from_ts)s::timestamptz IS NULL OR t.created_at >= %(from_ts)s::timestamptz)
      AND (%(to_ts)s::timestamptz   IS NULL OR t.created_at <  %(to_ts)s::timestamptz)
    ORDER BY t.created_at {direction}, t.transaction_id {direction}
    LIMIT %(limit)s
"""


@router.post("/transfers", response_model=TransferResponse)
def create_transfer(body: TransferRequest, identity: Identity = Depends(get_identity)):
    receiver_id = body.receiver_id
    if identity.role == "customer":
        if body.mode != "fixed" or body.receiver_account_number is None or identity.customer_id is None:
            raise ApiError(404, "not_found", "Not found")
        with get_connection() as conn:
            sender = conn.execute(
                "SELECT 1 FROM accounts WHERE account_id = %s AND customer_id = %s",
                (body.sender_id, identity.customer_id),
            ).fetchone()
            receiver = conn.execute(
                "SELECT account_id FROM accounts WHERE account_number = %s",
                (body.receiver_account_number.strip(),),
            ).fetchone()
        if sender is None or receiver is None:
            raise ApiError(404, "not_found", "Not found")
        receiver_id = receiver["account_id"]
    elif receiver_id is None:
        with get_connection() as conn:
            receiver = conn.execute(
                "SELECT account_id FROM accounts WHERE account_number = %s",
                (body.receiver_account_number.strip(),),
            ).fetchone()
        if receiver is None:
            raise ApiError(404, "account_not_found", "The receiver account does not exist")
        receiver_id = receiver["account_id"]
    if receiver_id is None:
        raise ApiError(404, "account_not_found", "The receiver account does not exist")

    # "fixed": mutex + stored procedure (commits, even a FAILED row, inside the lock).
    # "broken": INTENTIONALLY BUGGY demo, see services/transfer_broken.py.
    if body.mode == "broken":
        if identity.role != "admin":
            raise ApiError(404, "not_found", "Not found")
        outcome = transfer_broken(body.sender_id, receiver_id, body.amount)
    else:
        outcome = transfer_fixed(body.sender_id, receiver_id, body.amount)

    if not outcome.ok:
        raise ApiError(
            outcome.http_status,
            outcome.error_code or "transfer_failed",
            outcome.message,
            transaction_id=outcome.transaction_id,
        )

    return {
        "status": "SUCCESS",
        "transaction_id": outcome.transaction_id,
        "message": outcome.message,
        "mode": body.mode,
        "amount": body.amount,
        "sender": outcome.sender,
        "receiver": outcome.receiver if identity.role == "admin" else None,
    }


@router.get("/transactions", response_model=list[TransactionOut])
def list_transactions(
    from_ts: datetime | None = Query(default=None, alias="from", description="Inclusive"),
    to_ts: datetime | None = Query(default=None, alias="to", description="Exclusive"),
    limit: int = Query(default=100, ge=1, le=1000),
    order: Literal["asc", "desc"] = "asc",
    identity: Identity = Depends(get_identity),
):
    from_ts, to_ts = as_utc(from_ts), as_utc(to_ts)
    if from_ts and to_ts and from_ts > to_ts:
        raise ApiError(422, "validation_error", "'from' must not be after 'to'")
    sql = _HISTORY_SQL.format(direction="DESC" if order == "desc" else "ASC")
    if identity.role == "customer" and identity.customer_id is None:
        raise ApiError(404, "not_found", "Not found")
    with get_connection() as conn:
        return conn.execute(
            sql,
            {
                "customer_id": identity.customer_id if identity.role == "customer" else None,
                "from_ts": from_ts,
                "to_ts": to_ts,
                "limit": limit,
            },
        ).fetchall()
