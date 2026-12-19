def request_body(email="new.customer@example.com", account_number="NEW-ACCOUNT-1"):
    return {
        "customer": {
            "full_name": "New Customer",
            "email": email,
            "phone": "+1-555-0100",
        },
        "account": {
            "account_number": account_number,
            "initial_balance": "125.50",
        },
    }


def test_admin_creates_customer_account_and_shared_login(client):
    response = client.post("/api/admin/customers", json=request_body())
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["customer"]["email"] == "new.customer@example.com"
    assert result["account"]["account_number"] == "NEW-ACCOUNT-1"
    assert result["account"]["balance"] == "125.50"
    assert result["account"]["customer_id"] == result["customer"]["customer_id"]

    login = client.post(
        "/api/auth/login",
        json={
            "role": "customer",
            "email": "new.customer@example.com",
            "password": "temporary-test-customer-password",
        },
    )
    assert login.status_code == 200
    accounts = client.get("/api/accounts")
    assert [account["account_number"] for account in accounts.json()] == ["NEW-ACCOUNT-1"]


def test_duplicate_customer_email_is_reported_without_creating_account(client):
    response = client.post(
        "/api/admin/customers",
        json=request_body(email="priya.sharma@example.com", account_number="UNUSED-ACCOUNT"),
    )
    assert response.status_code == 409
    assert "email" in response.json()["error"]["message"].lower()
    accounts = client.get("/api/accounts").json()
    assert "UNUSED-ACCOUNT" not in {account["account_number"] for account in accounts}


def test_duplicate_account_number_rolls_back_customer_and_credential(client):
    response = client.post(
        "/api/admin/customers",
        json=request_body(email="must.rollback@example.com", account_number="ACC00000001"),
    )
    assert response.status_code == 409
    assert "account" in response.json()["error"]["message"].lower()
    customers = client.get("/api/customers").json()
    assert "must.rollback@example.com" not in {customer["email"] for customer in customers}

    login = client.post(
        "/api/auth/login",
        json={
            "role": "customer",
            "email": "must.rollback@example.com",
            "password": "temporary-test-customer-password",
        },
    )
    assert login.status_code == 401


def test_customer_cannot_call_admin_customer_creation(customer_client):
    response = customer_client.post("/api/admin/customers", json=request_body())
    assert response.status_code == 404


def test_onboarding_requires_configured_customer_password(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "customer_password", None)
    response = client.post("/api/admin/customers", json=request_body())
    assert response.status_code == 503
    assert "CUSTOMER_PASSWORD" in response.json()["error"]["message"]


def test_onboarding_rejects_customer_password_below_the_setup_policy(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "customer_password", "too-short")
    response = client.post("/api/admin/customers", json=request_body())
    assert response.status_code == 503
    assert "12 characters" in response.json()["error"]["message"]
