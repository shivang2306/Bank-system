from app.config import settings
from .conftest import TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD


def test_customer_data_is_scoped_to_its_owner(customer_client):
    customers = customer_client.get("/api/customers")
    assert customers.status_code == 200
    assert [customer["customer_id"] for customer in customers.json()] == [1]
    assert customer_client.get("/api/customers/2").status_code == 404

    accounts = customer_client.get("/api/accounts")
    assert accounts.status_code == 200
    assert {account["account_id"] for account in accounts.json()} == {1, 2}
    assert customer_client.get("/api/accounts?customer_id=2").status_code == 404
    assert customer_client.get("/api/accounts/3").status_code == 404
    assert customer_client.get("/api/accounts/3/statement").status_code == 404


def test_customer_cannot_create_accounts_or_use_broken_transfer(customer_client):
    account = customer_client.post("/api/accounts", json={"customer_id": 1})
    assert account.status_code == 404

    broken = customer_client.post(
        "/api/transfers",
        json={"sender_id": 1, "receiver_id": 3, "amount": "10.00", "mode": "broken"},
    )
    assert broken.status_code == 404

    account_id_transfer = customer_client.post(
        "/api/transfers",
        json={"sender_id": 1, "receiver_id": 3, "amount": "10.00", "mode": "fixed"},
    )
    assert account_id_transfer.status_code == 404


def test_customer_can_transfer_to_another_customer_without_receiver_details(customer_client, client):
    response = customer_client.post(
        "/api/transfers",
        json={
            "sender_id": 1,
            "receiver_account_number": "ACC00000003",
            "amount": "10.00",
            "mode": "fixed",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["sender"]["account_id"] == 1
    assert body["sender"]["balance"] == "9990.00"
    assert body.get("receiver") is None

    receiver = client.get("/api/accounts/3")
    assert receiver.status_code == 200
    assert receiver.json()["balance"] == "75010.00"


def test_customer_transaction_history_is_limited_to_owned_accounts(customer_client):
    rows = customer_client.get("/api/transactions?limit=1000")
    assert rows.status_code == 200
    assert 3 not in {row["transaction_id"] for row in rows.json()}


def test_admin_cookie_flags_and_admin_only_login_setting(client, monkeypatch):
    monkeypatch.setattr(settings, "cookie_secure", True)
    response = client.post(
        "/api/auth/login",
        json={"role": "admin", "email": TEST_ADMIN_EMAIL, "password": TEST_ADMIN_PASSWORD},
    )
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "secure" in cookie

    monkeypatch.setattr(settings, "admin_email", None)
    monkeypatch.setattr(settings, "admin_password", None)
    disabled = client.post(
        "/api/auth/login",
        json={"role": "admin", "email": TEST_ADMIN_EMAIL, "password": TEST_ADMIN_PASSWORD},
    )
    assert disabled.status_code == 404


def test_authentication_is_required(client):
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/accounts").status_code == 401
