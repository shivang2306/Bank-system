def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "up"}


def test_customer_crud(client):
    r = client.post("/api/customers", json={"full_name": "Test User", "email": "Test.User@Example.com", "phone": "+91-1"})
    assert r.status_code == 201
    created = r.json()
    assert created["customer_id"] > 5
    assert created["email"] == "test.user@example.com"

    assert client.get(f"/api/customers/{created['customer_id']}").json()["full_name"] == "Test User"
    ids = [c["customer_id"] for c in client.get("/api/customers").json()]
    assert created["customer_id"] in ids and 1 in ids

    dup = client.post("/api/customers", json={"full_name": "Other", "email": "test.user@example.com"})
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "conflict"

    assert client.get("/api/customers/99999").status_code == 404
    bad = client.post("/api/customers", json={"full_name": "", "email": "not-an-email"})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "validation_error"


def test_account_crud(client):
    cust = client.post("/api/customers", json={"full_name": "Acc Owner", "email": "acc.owner@example.com"}).json()

    r = client.post("/api/accounts", json={"customer_id": cust["customer_id"], "initial_balance": "1234.50"})
    assert r.status_code == 201
    acc = r.json()
    assert acc["balance"] == "1234.50"
    assert acc["account_number"] == f"ACC{acc['account_id']:08d}"
    assert acc["customer_name"] == "Acc Owner"

    assert client.get(f"/api/accounts/{acc['account_id']}").json() == acc
    mine = client.get(f"/api/accounts?customer_id={cust['customer_id']}").json()
    assert [a["account_id"] for a in mine] == [acc["account_id"]]
    assert len(client.get("/api/accounts").json()) >= 9

    explicit = client.post("/api/accounts", json={"customer_id": cust["customer_id"], "account_number": "CUSTOM-1"})
    assert explicit.status_code == 201 and explicit.json()["balance"] == "0.00"
    dup = client.post("/api/accounts", json={"customer_id": cust["customer_id"], "account_number": "CUSTOM-1"})
    assert dup.status_code == 409

    assert client.get("/api/accounts/99999").status_code == 404
    assert client.post("/api/accounts", json={"customer_id": 99999}).status_code == 404
    assert client.post("/api/accounts", json={"customer_id": 1, "initial_balance": "-5"}).status_code == 422
    assert client.post("/api/accounts", json={"customer_id": 1, "initial_balance": "1.234"}).status_code == 422
