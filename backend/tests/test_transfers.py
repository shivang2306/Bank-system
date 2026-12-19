from .conftest import balance_of


def test_successful_transfer(client):
    r = client.post("/api/transfers", json={"sender_id": 2, "receiver_id": 3, "amount": "2500.00", "mode": "fixed"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "SUCCESS"
    assert body["transaction_id"] >= 1000
    assert body["amount"] == "2500.00"
    assert body["sender"]["account_id"] == 2 and body["sender"]["balance"] == "42500.00"
    assert body["receiver"]["account_id"] == 3 and body["receiver"]["balance"] == "77500.00"

    assert balance_of(client, 2) == "42500.00"
    assert balance_of(client, 3) == "77500.00"

    rows = client.get("/api/transactions?limit=1000").json()
    row = next(t for t in rows if t["transaction_id"] == body["transaction_id"])
    assert row["status"] == "SUCCESS" and row["failure_reason"] is None
    assert row["sender_account_number"] == "ACC00000002" and row["receiver_account_number"] == "ACC00000003"


def test_decimal_precision_is_exact(client):
    r = client.post("/api/transfers", json={"sender_id": 4, "receiver_id": 6, "amount": "0.10"})
    assert r.status_code == 200
    assert r.json()["sender"]["balance"] == "25000.40"
    assert r.json()["receiver"]["balance"] == "18500.85"


def test_insufficient_funds(client):
    before = (balance_of(client, 1), balance_of(client, 2))
    r = client.post("/api/transfers", json={"sender_id": 1, "receiver_id": 2, "amount": "10000.01"})
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "insufficient_funds" and err["message"] == "Insufficient funds"
    assert err["transaction_id"] >= 1000

    assert (balance_of(client, 1), balance_of(client, 2)) == before

    rows = client.get("/api/transactions?limit=1000").json()
    failed = [t for t in rows if t["transaction_id"] == err["transaction_id"]]
    assert len(failed) == 1
    assert failed[0]["status"] == "FAILED" and failed[0]["failure_reason"] == "Insufficient funds"
    assert failed[0]["amount"] == "10000.01"
    assert not [t for t in rows if t["transaction_id"] >= 1000 and t["status"] == "SUCCESS"]


def test_exact_balance_can_be_sent(client):
    r = client.post("/api/transfers", json={"sender_id": 1, "receiver_id": 2, "amount": "10000.00"})
    assert r.status_code == 200
    assert r.json()["sender"]["balance"] == "0.00"


def test_unknown_account_is_404(client):
    r = client.post("/api/transfers", json={"sender_id": 1, "receiver_id": 99999, "amount": "10.00"})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "account_not_found"
    assert balance_of(client, 1) == "10000.00"


def test_validation_is_422(client):
    base = {"sender_id": 1, "receiver_id": 2}
    assert client.post("/api/transfers", json={**base, "amount": "0"}).status_code == 422
    assert client.post("/api/transfers", json={**base, "amount": "-5"}).status_code == 422
    assert client.post("/api/transfers", json={**base, "amount": "1.005"}).status_code == 422
    assert client.post("/api/transfers", json={**base, "amount": "abc"}).status_code == 422
    assert client.post("/api/transfers", json={**base}).status_code == 422
    assert client.post("/api/transfers", json={**base, "amount": "5", "mode": "nonsense"}).status_code == 422
    same = client.post("/api/transfers", json={"sender_id": 1, "receiver_id": 1, "amount": "5"})
    assert same.status_code == 422
    assert same.json()["error"]["message"] == "Sender and receiver must be different accounts"
    assert balance_of(client, 1) == "10000.00"


def test_transactions_filters(client):
    client.post("/api/transfers", json={"sender_id": 2, "receiver_id": 3, "amount": "1.00"})
    assert client.get("/api/transactions?to=2000-01-01").json() == []
    assert client.get("/api/transactions?from=2999-01-01").json() == []
    assert len(client.get("/api/transactions?limit=2").json()) == 2
    desc = client.get("/api/transactions?order=desc&limit=1").json()
    assert desc[0]["transaction_id"] >= 1000
    assert client.get("/api/transactions?from=2026-02-01&to=2026-01-01").status_code == 422
    assert client.get("/api/transactions?limit=0").status_code == 422


def test_broken_mode_single_transfer_works_but_writes_no_history(client):
    r = client.post("/api/transfers", json={"sender_id": 2, "receiver_id": 3, "amount": "100.00", "mode": "broken"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["transaction_id"] is None and body["mode"] == "broken"
    assert body["sender"]["balance"] == "44900.00" and body["receiver"]["balance"] == "75100.00"
    rows = client.get("/api/transactions?limit=1000").json()
    assert not [t for t in rows if t["transaction_id"] >= 1000]  # no bogus rows


def test_broken_mode_error_mapping(client):
    base = {"mode": "broken"}
    assert client.post("/api/transfers", json={**base, "sender_id": 1, "receiver_id": 2, "amount": "10000.01"}).status_code == 409
    assert client.post("/api/transfers", json={**base, "sender_id": 1, "receiver_id": 999, "amount": "1"}).status_code == 404
    assert client.post("/api/transfers", json={**base, "sender_id": 1, "receiver_id": 1, "amount": "1"}).status_code == 422
    assert balance_of(client, 1) == "10000.00"
