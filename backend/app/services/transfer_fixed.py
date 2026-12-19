"""Correct transfer: per-account mutex + the transfer_money stored procedure.

use_mutex=True  -> "fixed":   in-process locks (locks.py) AND DB row locks.
use_mutex=False -> "db_only": mutex bypassed; only the procedure's
                   SELECT ... FOR UPDATE (rows locked in account_id order)
                   protects the balances. Still correct, which is the answer to
                   "what if the mutex is bypassed?".

The commit happens when the connection block exits, INSIDE the critical
section, so the next thread only gets the lock after this transfer is durable.
The commit also happens for a FAILED result, so the FAILED history row the
procedure wrote is kept.
"""
from __future__ import annotations

from contextlib import nullcontext
from decimal import Decimal

from ..db import get_connection
from ..locks import account_locks
from .common import TransferOutcome, failed_outcome, fetch_balances


def transfer_fixed(
    sender_id: int,
    receiver_id: int,
    amount: Decimal,
    *,
    use_mutex: bool = True,
    with_balances: bool = True,
) -> TransferOutcome:
    guard = account_locks(sender_id, receiver_id) if use_mutex else nullcontext()
    with guard:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT status, transaction_id, message "
                "FROM transfer_money(%s::bigint, %s::bigint, %s::numeric)",
                (sender_id, receiver_id, amount),
            ).fetchone()

            if row["status"] == "SUCCESS":
                sender = receiver = None
                if with_balances:
                    sender, receiver = fetch_balances(conn, sender_id, receiver_id)
                outcome = TransferOutcome(
                    ok=True,
                    transaction_id=row["transaction_id"],
                    message=row["message"],
                    sender=sender,
                    receiver=receiver,
                )
            else:
                outcome = failed_outcome(row["message"], row["transaction_id"])
        # connection block exited -> committed; the mutex is still held here.
    return outcome
