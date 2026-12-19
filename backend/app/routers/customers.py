from __future__ import annotations

from fastapi import APIRouter, Depends

from ..auth import Identity, get_identity, require_admin
from ..db import get_connection
from ..errors import ApiError
from ..schemas import CustomerCreate, CustomerOut

router = APIRouter(prefix="/customers", tags=["customers"])

_COLS = "customer_id, full_name, email, phone, created_at"


@router.get("", response_model=list[CustomerOut])
def list_customers(identity: Identity = Depends(get_identity)):
    with get_connection() as conn:
        if identity.role == "customer":
            if identity.customer_id is None:
                raise ApiError(404, "not_found", "Not found")
            return conn.execute(
                f"SELECT {_COLS} FROM customers WHERE customer_id = %s",
                (identity.customer_id,),
            ).fetchall()
        return conn.execute(f"SELECT {_COLS} FROM customers ORDER BY customer_id").fetchall()


@router.post("", response_model=CustomerOut, status_code=201)
def create_customer(body: CustomerCreate, _: Identity = Depends(require_admin)):
    with get_connection() as conn:
        # A duplicate email raises UniqueViolation -> clean 409 in main.py.
        return conn.execute(
            f"INSERT INTO customers (full_name, email, phone) VALUES (%s, %s, %s) RETURNING {_COLS}",
            (body.full_name.strip(), body.email.strip().lower(), body.phone),
        ).fetchone()


@router.get("/{customer_id}", response_model=CustomerOut)
def get_customer(customer_id: int, identity: Identity = Depends(get_identity)):
    if identity.role == "customer":
        if identity.customer_id is None or customer_id != identity.customer_id:
            raise ApiError(404, "customer_not_found", f"Customer {customer_id} does not exist")
    with get_connection() as conn:
        row = conn.execute(
            f"SELECT {_COLS} FROM customers WHERE customer_id = %s", (customer_id,)
        ).fetchone()
    if row is None:
        raise ApiError(404, "customer_not_found", f"Customer {customer_id} does not exist")
    return row
