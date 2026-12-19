"""Pydantic models. Money is Decimal end to end and serialises as a JSON string."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

BIGINT_MAX = 2**63 - 1
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


# ---- customers -------------------------------------------------------------
class CustomerCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    email: str = Field(max_length=254, pattern=EMAIL_PATTERN)
    phone: str | None = Field(default=None, max_length=40)


class CustomerOut(BaseModel):
    customer_id: int
    full_name: str
    email: str
    phone: str | None
    created_at: datetime


# ---- accounts --------------------------------------------------------------
class AccountDetails(BaseModel):
    account_number: str | None = Field(default=None, min_length=1, max_length=40)
    initial_balance: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=14, decimal_places=2)


class AccountCreate(AccountDetails):
    # When omitted, the account endpoint generates ACC + the account ID.
    customer_id: int = Field(ge=1, le=BIGINT_MAX)


class AccountOpening(AccountDetails):
    account_number: str = Field(min_length=1, max_length=40)


class CustomerAccountCreate(BaseModel):
    customer: CustomerCreate
    account: AccountOpening


class AccountOut(BaseModel):
    account_id: int
    account_number: str
    customer_id: int
    customer_name: str
    balance: Decimal
    created_at: datetime


class CustomerAccountOut(BaseModel):
    customer: CustomerOut
    account: AccountOut


class AccountBalance(BaseModel):
    account_id: int
    account_number: str
    balance: Decimal


class StatementEntry(BaseModel):
    transaction_id: int
    created_at: datetime
    direction: Literal["DEBIT", "CREDIT"]
    counterparty_account_id: int
    counterparty_account_number: str
    counterparty_name: str
    amount: Decimal
    status: Literal["SUCCESS", "FAILED"]
    failure_reason: str | None


class Statement(BaseModel):
    account: AccountOut
    from_: datetime | None = Field(default=None, serialization_alias="from")
    to: datetime | None = None
    entries: list[StatementEntry]

    model_config = {"populate_by_name": True}


# ---- transfers -------------------------------------------------------------
class TransferRequest(BaseModel):
    sender_id: int = Field(ge=1, le=BIGINT_MAX)
    receiver_id: int | None = Field(default=None, ge=1, le=BIGINT_MAX)
    receiver_account_number: str | None = Field(default=None, min_length=1, max_length=40)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    # "fixed" = mutex + stored procedure. "broken" = intentionally buggy demo.
    # ("db_only" exists in the simulation only.)
    mode: Literal["fixed", "broken"] = "fixed"

    @model_validator(mode="after")
    def _one_receiver(self):
        if (self.receiver_id is None) == (self.receiver_account_number is None):
            raise ValueError("Provide either receiver_id or receiver_account_number")
        return self


class TransferResponse(BaseModel):
    status: Literal["SUCCESS"]
    transaction_id: int | None  # None in broken mode: it writes no history row
    message: str
    mode: str
    amount: Decimal
    sender: AccountBalance
    receiver: AccountBalance | None = None


class TransactionOut(BaseModel):
    transaction_id: int
    created_at: datetime
    status: Literal["SUCCESS", "FAILED"]
    amount: Decimal
    failure_reason: str | None
    sender_account_number: str
    sender_name: str
    receiver_account_number: str
    receiver_name: str


# ---- simulation ------------------------------------------------------------
MAX_SIM_TRANSFERS = 500


class SimulationRequest(BaseModel):
    mode: Literal["broken", "fixed", "db_only"]
    num_threads: int = Field(default=10, ge=1, le=50)
    transfers_per_thread: int = Field(default=5, ge=1, le=20)
    amount: Decimal = Field(default=Decimal("10.00"), gt=0, le=Decimal("10000.00"), max_digits=14, decimal_places=2)
    scenario: Literal["same_account_contention", "random_mix"] = "same_account_contention"

    @model_validator(mode="after")
    def _cap_total(self):
        if self.num_threads * self.transfers_per_thread > MAX_SIM_TRANSFERS:
            raise ValueError(
                f"num_threads * transfers_per_thread must be at most {MAX_SIM_TRANSFERS}"
            )
        return self


class ThreadResult(BaseModel):
    thread_id: int
    attempted: int
    succeeded: int
    failed: int
    duration_ms: float
    failure_reasons: dict[str, int]


class AccountCheck(BaseModel):
    account_id: int
    account_number: str
    initial_balance: Decimal
    expected_balance: Decimal
    actual_balance: Decimal
    difference: Decimal  # actual - expected; non-zero means a lost update


class SimulationResult(BaseModel):
    mode: str
    scenario: str
    num_threads: int
    transfers_per_thread: int
    amount: Decimal
    transfers_planned: int
    transfers_skipped: int
    duration_ms: float
    successes: int
    failures: int
    expected_successes: int
    expected_failures: int
    total_money_before: Decimal
    total_money_after: Decimal
    money_delta: Decimal  # after - before; non-zero = money created/destroyed
    discrepancy: Decimal  # sum of |actual - expected| over affected accounts
    hot_account_id: int
    hot_account_ok: bool  # hot balance == initial - successful debits + credits
    integrity_ok: bool
    accounts: list[AccountCheck]
    threads: list[ThreadResult]


class SimulationReset(BaseModel):
    transactions_deleted: int
    balances_restored: int
