"""Race-condition simulation: N threads start together and hammer the transfer code.

expected balances = what a perfect sequential run of the PLAN would leave
(only transfers that logically can succeed). actual = what the database holds
afterwards. Any difference is a lost update.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from collections import Counter
from decimal import Decimal

from ..db import get_connection
from ..errors import ApiError
from ..schemas import SimulationRequest
from .transfer_broken import transfer_broken
from .transfer_fixed import transfer_fixed

logger = logging.getLogger("bank.simulation")

HOT_ACCOUNT_ID = 1
CONTENTION_RECEIVER_ID = 2

# Balances written by db/04_seed.sql. Keep in sync with that file.
SEED_BALANCES = {
    1: Decimal("10000.00"), 2: Decimal("45000.00"), 3: Decimal("75000.00"), 4: Decimal("25000.50"),
    5: Decimal("100000.00"), 6: Decimal("18500.75"), 7: Decimal("62000.00"), 8: Decimal("33000.25"),
}
SEED_TRANSACTION_LIMIT = 1000  # transaction_id < 1000 is seed history
SIMULATION_TRANSACTION_LIMIT = 1_000_000_000

# One simulation (or reset) at a time: two at once would invalidate "expected".
_busy = threading.Lock()


def _snapshot() -> dict[int, dict]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT account_id, account_number, balance FROM accounts ORDER BY account_id"
        ).fetchall()
    return {r["account_id"]: r for r in rows}


def _build_plan(req: SimulationRequest, before: dict[int, dict]) -> list[tuple[int, int] | None]:
    total = req.num_threads * req.transfers_per_thread
    if req.scenario == "same_account_contention":
        return [(HOT_ACCOUNT_ID, CONTENTION_RECEIVER_ID)] * total

    # random_mix: random pairs, but never plan more debits from an account than
    # its starting balance. Then every planned transfer can succeed in ANY
    # order (credits only add), so the expected result is deterministic.
    rng = random.Random()
    capacity = {a: row["balance"] for a, row in before.items()}
    ids = list(before)
    plan: list[tuple[int, int] | None] = []
    for _ in range(total):
        senders = [a for a in ids if capacity[a] >= req.amount]
        if not senders or len(ids) < 2:
            plan.append(None)
            continue
        sender = rng.choice(senders)
        receiver = rng.choice([a for a in ids if a != sender])
        capacity[sender] -= req.amount
        plan.append((sender, receiver))
    return plan


def _ideal_run(plan, before, amount):
    """Sequential, race-free run of the plan: the answer a correct system must give."""
    balances = {a: row["balance"] for a, row in before.items()}
    successes = failures = 0
    for pair in plan:
        if pair is None:
            continue
        sender, receiver = pair
        if balances[sender] >= amount:
            balances[sender] -= amount
            balances[receiver] += amount
            successes += 1
        else:
            failures += 1
    return balances, successes, failures


def _do_transfer(mode: str, sender: int, receiver: int, amount: Decimal):
    if mode == "broken":
        return transfer_broken(sender, receiver, amount, with_balances=False)
    return transfer_fixed(sender, receiver, amount, use_mutex=(mode == "fixed"), with_balances=False)


def run_simulation(req: SimulationRequest) -> dict:
    if not _busy.acquire(blocking=False):
        raise ApiError(409, "simulation_running", "Another simulation or reset is still running")
    try:
        return _run(req)
    finally:
        _busy.release()


def _run(req: SimulationRequest) -> dict:
    before = _snapshot()
    plan = _build_plan(req, before)
    expected, expected_ok, expected_fail = _ideal_run(plan, before, req.amount)
    chunks = [
        plan[i * req.transfers_per_thread:(i + 1) * req.transfers_per_thread]
        for i in range(req.num_threads)
    ]

    barrier = threading.Barrier(req.num_threads)
    records: list[dict] = [{} for _ in range(req.num_threads)]

    def worker(index: int) -> None:
        rec = {"thread_id": index, "attempted": 0, "succeeded": 0, "failed": 0,
               "duration_ms": 0.0, "reasons": Counter(), "ok_pairs": []}
        records[index] = rec
        try:
            barrier.wait(timeout=60)  # every thread is released at the same instant
        except threading.BrokenBarrierError:
            rec["reasons"]["barrier broken"] += 1
            return
        started = time.perf_counter()
        for pair in chunks[index]:
            if pair is None:
                continue
            sender, receiver = pair
            rec["attempted"] += 1
            try:
                outcome = _do_transfer(req.mode, sender, receiver, req.amount)
            except ApiError as exc:
                rec["failed"] += 1
                rec["reasons"][exc.message] += 1
                continue
            except Exception as exc:  # noqa: BLE001 - one bad transfer must not kill the run
                logger.exception("simulation transfer crashed")
                rec["failed"] += 1
                rec["reasons"][f"error: {type(exc).__name__}"] += 1
                continue
            if outcome.ok:
                rec["succeeded"] += 1
                rec["ok_pairs"].append(pair)
            else:
                rec["failed"] += 1
                rec["reasons"][outcome.message] += 1
        rec["duration_ms"] = round((time.perf_counter() - started) * 1000, 1)

    threads = [threading.Thread(target=worker, args=(i,), name=f"sim-{i}", daemon=True)
               for i in range(req.num_threads)]
    run_started = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    duration_ms = round((time.perf_counter() - run_started) * 1000, 1)
    if any(t.is_alive() for t in threads):
        raise ApiError(500, "simulation_timeout", "Simulation threads did not finish in time")

    after = _snapshot()

    # What the threads REPORTED as successful. A correct system's balances must match it.
    reported = {a: row["balance"] for a, row in before.items()}
    for rec in records:
        for sender, receiver in rec.get("ok_pairs", []):
            reported[sender] -= req.amount
            reported[receiver] += req.amount

    affected = sorted({a for pair in plan if pair for a in pair})
    accounts = []
    discrepancy = Decimal("0.00")
    for a in affected:
        diff = after[a]["balance"] - expected[a]
        discrepancy += abs(diff)
        accounts.append({
            "account_id": a,
            "account_number": after[a]["account_number"],
            "initial_balance": before[a]["balance"],
            "expected_balance": expected[a],
            "actual_balance": after[a]["balance"],
            "difference": diff,
        })

    total_before = sum((r["balance"] for r in before.values()), Decimal("0.00"))
    total_after = sum((r["balance"] for r in after.values()), Decimal("0.00"))
    successes = sum(r["succeeded"] for r in records)
    failures = sum(r["failed"] for r in records)
    hot_ok = after[HOT_ACCOUNT_ID]["balance"] == reported[HOT_ACCOUNT_ID]
    integrity_ok = (
        total_after == total_before
        and hot_ok
        and discrepancy == 0
        and successes == expected_ok
    )

    return {
        "mode": req.mode,
        "scenario": req.scenario,
        "num_threads": req.num_threads,
        "transfers_per_thread": req.transfers_per_thread,
        "amount": req.amount,
        "transfers_planned": sum(1 for p in plan if p),
        "transfers_skipped": sum(1 for p in plan if p is None),
        "duration_ms": duration_ms,
        "successes": successes,
        "failures": failures,
        "expected_successes": expected_ok,
        "expected_failures": expected_fail,
        "total_money_before": total_before,
        "total_money_after": total_after,
        "money_delta": total_after - total_before,
        "discrepancy": discrepancy,
        "hot_account_id": HOT_ACCOUNT_ID,
        "hot_account_ok": hot_ok,
        "integrity_ok": integrity_ok,
        "accounts": accounts,
        "threads": [
            {"thread_id": r["thread_id"], "attempted": r["attempted"], "succeeded": r["succeeded"],
             "failed": r["failed"], "duration_ms": r["duration_ms"],
             "failure_reasons": dict(r["reasons"])}
            for r in records
        ],
    }


def reset_simulation() -> dict:
    """Restore the seed balances and delete simulation/API transactions.

    Seed history (id < 1000) and transactions at or above 1,000,000,000 are kept.
    """
    if not _busy.acquire(blocking=False):
        raise ApiError(409, "simulation_running", "Another simulation or reset is still running")
    try:
        with get_connection() as conn:
            deleted = conn.execute(
                "DELETE FROM transactions WHERE transaction_id >= %s AND transaction_id < %s",
                (SEED_TRANSACTION_LIMIT, SIMULATION_TRANSACTION_LIMIT),
            ).rowcount
            restored = 0
            for account_id, balance in SEED_BALANCES.items():
                # No transfer context is set, so the debit trigger does nothing here.
                restored += conn.execute(
                    "UPDATE accounts SET balance = %s WHERE account_id = %s", (balance, account_id)
                ).rowcount
        return {"transactions_deleted": deleted, "balances_restored": restored}
    finally:
        _busy.release()
