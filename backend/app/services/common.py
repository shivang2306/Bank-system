"""Pieces shared by the transfer implementations."""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

import psycopg

from ..schemas import AccountBalance


@dataclass
class TransferOutcome:
    ok: bool
    transaction_id: int | None
    message: str
    http_status: int = 200
    error_code: str | None = None
    sender: AccountBalance | None = None
    receiver: AccountBalance | None = None


_VALIDATION_MESSAGES = (
    "Sender and receiver are required",
    "Sender and receiver must be different accounts",
    "Amount must be greater than zero",
    "Amount exceeds the allowed maximum",
)
_NOT_FOUND = re.compile(r"^Account \d+ does not exist$")


def classify_failure(message: str) -> tuple[int, str]:
    """Map a safe failure message to (HTTP status, error code)."""
    if message == "Insufficient funds":
        return 409, "insufficient_funds"
    if _NOT_FOUND.match(message):
        return 404, "account_not_found"
    if message in _VALIDATION_MESSAGES:
        return 422, "validation_error"
    return 500, "transfer_failed"


def failed_outcome(message: str, transaction_id: int | None = None) -> TransferOutcome:
    status, code = classify_failure(message)
    return TransferOutcome(
        ok=False, transaction_id=transaction_id, message=message,
        http_status=status, error_code=code,
    )


def fetch_balances(conn: psycopg.Connection, sender_id: int, receiver_id: int):
    rows = conn.execute(
        "SELECT account_id, account_number, balance FROM accounts WHERE account_id = ANY(%s)",
        ([sender_id, receiver_id],),
    ).fetchall()
    by_id = {r["account_id"]: AccountBalance(**r) for r in rows}
    return by_id.get(sender_id), by_id.get(receiver_id)


__all__ = ["TransferOutcome", "classify_failure", "failed_outcome", "fetch_balances", "Decimal"]
