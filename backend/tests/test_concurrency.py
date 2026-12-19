"""Proof of the race condition and of its fixes.

- broken : lost updates must appear (checked over several runs, see N_BROKEN_RUNS)
- fixed  : mutex + stored procedure, never a discrepancy
- db_only: mutex bypassed, stored procedure only, never a discrepancy
"""
import pytest

N_BROKEN_RUNS = 5
N_CORRECT_RUNS = 5


def run_sim(client, **overrides):
    client.post("/api/simulation/reset")
    body = {"mode": "fixed", "num_threads": 20, "transfers_per_thread": 5,
            "amount": "10.00", "scenario": "same_account_contention", **overrides}
    r = client.post("/api/simulation/run", json=body)
    assert r.status_code == 200, r.text
    return r.json()


# ---- (a) broken mode loses updates -----------------------------------------
def test_broken_mode_produces_discrepancy(client):
    results = [run_sim(client, mode="broken", num_threads=10) for _ in range(N_BROKEN_RUNS)]
    bad = [r for r in results if not r["integrity_ok"]]
    assert bad, "broken mode never produced a discrepancy in %d runs" % N_BROKEN_RUNS
    first = bad[0]
    assert float(first["discrepancy"]) > 0
    assert first["hot_account_ok"] is False  # balance != initial - reported successful debits
    hot = next(a for a in first["accounts"] if a["account_id"] == 1)
    assert hot["actual_balance"] != hot["expected_balance"]
    # Threads all reported success, but the balance only reflects a few of them.
    assert first["successes"] == first["expected_successes"] == 50


def test_broken_mode_writes_no_history_rows(client):
    run_sim(client, mode="broken", num_threads=5, transfers_per_thread=2)
    rows = client.get("/api/transactions?limit=1000").json()
    assert not [t for t in rows if t["transaction_id"] >= 1000]


# ---- (b) fixed, (c) db_only, (e) money conserved ---------------------------
@pytest.mark.parametrize("mode", ["fixed", "db_only"])
@pytest.mark.parametrize("scenario", ["same_account_contention", "random_mix"])
def test_correct_modes_have_zero_discrepancy(client, mode, scenario):
    for _ in range(N_CORRECT_RUNS):
        r = run_sim(client, mode=mode, scenario=scenario)
        assert r["discrepancy"] == "0.00", r
        assert r["integrity_ok"] is True
        assert r["hot_account_ok"] is True
        assert r["total_money_before"] == r["total_money_after"]
        assert r["money_delta"] == "0.00"
        assert r["successes"] == r["expected_successes"]
        assert r["failures"] == r["expected_failures"]
        assert all(a["difference"] == "0.00" for a in r["accounts"])


@pytest.mark.parametrize("mode", ["fixed", "db_only"])
def test_hot_account_final_balance_is_exact(client, mode):
    r = run_sim(client, mode=mode, num_threads=20, transfers_per_thread=5, amount="10.00")
    assert r["successes"] == 100 and r["failures"] == 0
    hot = next(a for a in r["accounts"] if a["account_id"] == 1)
    assert hot["actual_balance"] == "9000.00"  # 10000 - 100 * 10


# ---- (d) failing transfers under concurrency -------------------------------
@pytest.mark.parametrize("mode", ["fixed", "db_only"])
def test_insufficient_funds_under_contention(client, mode):
    # 10 threads x 3000 from a 10000 account: exactly 3 can succeed.
    r = run_sim(client, mode=mode, num_threads=10, transfers_per_thread=1, amount="3000.00")
    assert r["successes"] == 3 and r["failures"] == 7
    assert r["integrity_ok"] is True
    hot = next(a for a in r["accounts"] if a["account_id"] == 1)
    assert hot["actual_balance"] == "1000.00"
    rows = client.get("/api/transactions?limit=1000").json()
    new = [t for t in rows if t["transaction_id"] >= 1000]
    assert sum(t["status"] == "SUCCESS" for t in new) == 3
    failed = [t for t in new if t["status"] == "FAILED"]
    assert len(failed) == 7 and all(t["failure_reason"] == "Insufficient funds" for t in failed)


# ---- reset and validation --------------------------------------------------
def test_reset_restores_seed_and_keeps_history(client):
    run_sim(client, mode="fixed", num_threads=5, transfers_per_thread=2)
    r = client.post("/api/simulation/reset")
    assert r.status_code == 200
    assert r.json()["transactions_deleted"] >= 10 and r.json()["balances_restored"] == 8
    assert client.get("/api/accounts/1").json()["balance"] == "10000.00"
    rows = client.get("/api/transactions?limit=1000").json()
    assert sorted(t["transaction_id"] for t in rows) == [1, 2, 3, 4, 5, 6]


@pytest.mark.parametrize("override", [
    {"num_threads": 0}, {"num_threads": 51}, {"transfers_per_thread": 0},
    {"transfers_per_thread": 21}, {"amount": "0"}, {"amount": "-1"},
    {"amount": "10000.01"}, {"amount": "1.234"}, {"mode": "nope"}, {"scenario": "nope"},
    {"num_threads": 50, "transfers_per_thread": 20},  # 1000 total > 500 cap
])
def test_simulation_bounds_are_validated(client, override):
    body = {"mode": "fixed", "num_threads": 2, "transfers_per_thread": 2, "amount": "1.00",
            "scenario": "same_account_contention", **override}
    assert client.post("/api/simulation/run", json=body).status_code == 422
