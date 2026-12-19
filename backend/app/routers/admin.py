from __future__ import annotations

from fastapi import APIRouter, Depends

from ..auth import Identity, require_admin
from ..config import settings
from ..db import get_connection
from ..errors import ApiError
from ..schemas import CustomerAccountCreate, CustomerAccountOut
from ..security import hash_password

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/customers", response_model=CustomerAccountOut, status_code=201)
def create_customer_with_account(
    body: CustomerAccountCreate,
    _: Identity = Depends(require_admin),
):
    if not settings.customer_password:
        raise ApiError(
            503,
            "customer_password_not_configured",
            "Set CUSTOMER_PASSWORD before creating customers.",
        )
    if len(settings.customer_password) < 12:
        raise ApiError(
            503,
            "customer_password_invalid",
            "CUSTOMER_PASSWORD must contain at least 12 characters.",
        )

    account_number = body.account.account_number.strip()
    if not account_number:
        raise ApiError(422, "validation_error", "Account number must not be blank")
    password_hash = hash_password(settings.customer_password)

    with get_connection() as conn:
        customer = conn.execute(
            "INSERT INTO customers (full_name, email, phone) "
            "VALUES (%s, %s, %s) "
            "RETURNING customer_id, full_name, email, phone, created_at",
            (
                body.customer.full_name.strip(),
                body.customer.email.strip().lower(),
                body.customer.phone,
            ),
        ).fetchone()
        conn.execute(
            "INSERT INTO credentials (customer_id, password_hash) VALUES (%s, %s)",
            (customer["customer_id"], password_hash),
        )
        account = conn.execute(
            "INSERT INTO accounts (account_number, customer_id, balance) "
            "VALUES (%s, %s, %s) "
            "RETURNING account_id, account_number, customer_id, balance, created_at",
            (account_number, customer["customer_id"], body.account.initial_balance),
        ).fetchone()

    return {
        "customer": customer,
        "account": {**account, "customer_name": customer["full_name"]},
    }
