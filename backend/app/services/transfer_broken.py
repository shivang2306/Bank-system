"""
############################################################################
#  INTENTIONALLY BUGGY - demo only.                                        #
#  Never use this for real money. It exists to show a lost-update race.    #
############################################################################

What is wrong on purpose:
  1. Plain SELECT of the balances, no FOR UPDATE, so nothing stops another
     transfer from changing the same rows after we read them.
  2. An artificial delay (BROKEN_DELAY_MS) between the read and the write,
     which widens the race window so the bug shows up reliably.
  3. New balances are computed in Python from the STALE read and written as
     absolute values, so a concurrent update is silently overwritten.
  4. The two UPDATEs run in autocommit mode: each is its own transaction, so
     the debit and the credit are not atomic.
  5. No mutex and no stored procedure.

It writes no history rows: the debit trigger does nothing without the
transfer context that only transfer_money() sets, so no bogus rows appear.
"""
from __future__ import annotations

import time
from decimal import Decimal

from ..config import settings
from ..db import get_connection
from .common import TransferOutcome, failed_outcome, fetch_balances


def transfer_broken(
    sender_id: int,
    receiver_id: int,
    amount: Decimal,
    *,
    with_balances: bool = True,
) -> TransferOutcome:
    if sender_id == receiver_id:
        return failed_outcome("Sender and receiver must be different accounts")

    with get_connection() as conn:
        conn.autocommit = True  # BUG: every statement commits on its own
        try:
            # BUG: no FOR UPDATE. These values can be stale a moment later.
            sender = conn.execute(
                "SELECT balance FROM accounts WHERE account_id = %s", (sender_id,)
            ).fetchone()
            receiver = conn.execute(
                "SELECT balance FROM accounts WHERE account_id = %s", (receiver_id,)
            ).fetchone()
            if sender is None:
                return failed_outcome(f"Account {sender_id} does not exist")
            if receiver is None:
                return failed_outcome(f"Account {receiver_id} does not exist")
            if sender["balance"] < amount:
                return failed_outcome("Insufficient funds")

            new_sender_balance = sender["balance"] - amount
            new_receiver_balance = receiver["balance"] + amount

            # BUG: wait between read and write so other threads read the same value.
            time.sleep(settings.broken_delay_ms / 1000.0)

            # BUG: absolute writes from the stale read, as two separate statements.
            conn.execute(
                "UPDATE accounts SET balance = %s WHERE account_id = %s",
                (new_sender_balance, sender_id),
            )
            conn.execute(
                "UPDATE accounts SET balance = %s WHERE account_id = %s",
                (new_receiver_balance, receiver_id),
            )

            s = r = None
            if with_balances:
                s, r = fetch_balances(conn, sender_id, receiver_id)
            return TransferOutcome(
                ok=True,
                transaction_id=None,
                message="Transfer completed (BROKEN mode: race-prone, no history row)",
                sender=s,
                receiver=r,
            )
        finally:
            conn.autocommit = False  # the pool hands this connection to others
