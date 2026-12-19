
## Project summary

This is a local full-stack bank transfer demo built with:

- PostgreSQL 15+ (tested locally on PostgreSQL 16)
- Python 3.11+ and FastAPI
- Psycopg 3 connection pool
- Pydantic settings and request/response models
- Plain HTML, CSS, and vanilla JavaScript ES modules
- Pytest integration tests against a real PostgreSQL database

The project demonstrates:

1. Atomic transfers and transaction history
2. Lost-update concurrency bugs and fixes
3. PostgreSQL row locking and deadlock prevention
4. Stored procedures and triggers
5. SQL indexing and `EXPLAIN ANALYZE`
6. A plain-JavaScript dashboard for observing and comparing the behavior

There is no Docker setup and no Node build step.

## Repository layout

```text
bank/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI app, API routers, error handlers, static mount
│   │   ├── config.py               # Environment settings
│   │   ├── db.py                   # PostgreSQL connection pool
│   │   ├── locks.py                # In-process per-account mutexes
│   │   ├── schemas.py              # Pydantic API models
│   │   ├── services/               # Transfer and simulation logic
│   │   └── routers/                # HTTP endpoint modules
│   └── tests/                      # Tests against the real database
├── db/
│   ├── 01_schema.sql               # Tables and base indexes
│   ├── 02_procedure_transfer.sql   # Atomic transfer stored procedure
│   ├── 03_trigger_logging.sql      # SUCCESS transaction trigger
│   ├── 04_seed.sql                 # Seed customers, accounts, balances, history
│   └── 05_auth.sql                 # Idempotent customer/admin auth migration
├── frontend/
│   ├── index.html
│   ├── css/style.css
│   └── js/
│       ├── app.js                  # Hash router and page lifecycle
│       ├── api.js                  # API/error handling
│       ├── ui.js                   # DOM and formatting helpers
│       └── pages/                  # One module per UI page
├── scripts/init_db.py               # Creates or resets the database schema
├── scripts/set_customer_passwords.py # Sets customer password hashes without resetting data
├── .env.example
├── README.md
└── DECISIONS.md
```

Run commands assume the working directory is `bank/`.

## Setup

Prerequisites:

- PostgreSQL 15 or newer
- Python 3.11 or newer

Create the database role and database once:

```sql
CREATE ROLE bank LOGIN PASSWORD 'bank';
CREATE DATABASE bank OWNER bank;
```

Create `.env` from `.env.example` and install dependencies:

```powershell
Copy-Item .env.example .env
python -m pip install -r backend/requirements.txt
python scripts/init_db.py
```

The auth migration applies on app startup and when `init_db.py` is run against an existing
database. `--reset` remains destructive and is only for rebuilding disposable databases.

Set `COOKIE_SECURE=false` in local `.env` only when using local plain HTTP. Production defaults
to secure cookies. Admin login requires both `ADMIN_EMAIL` and `ADMIN_PASSWORD`; without them it
is disabled. To provision customer passwords, run `python scripts/set_customer_passwords.py`
from the project root and provide `CUSTOMER_PASSWORD` or enter it at the hidden prompt.

Do not commit `.env`. It may contain database credentials.

## Running

From `bank/backend`:

```powershell
uvicorn app.main:app --port 8000 --workers 1
```

Only one worker is supported for the in-process mutex demo. The database row-locking implementation remains correct across workers, but the application mutex registry does not.

URLs:

- UI: `http://localhost:8000/`
- Swagger: `http://localhost:8000/docs`
- Health: `http://localhost:8000/api/health`

Tests:

```powershell
cd backend
pytest
```

Tests require a real, initialized PostgreSQL database. The fixture restores the seed state before and after every test.

## Database model

### customers

Fields include `customer_id`, `full_name`, `email`, `phone`, and `created_at`.

Email is unique. Deleting a customer is restricted while accounts still reference it.

### accounts

Fields include `account_id`, `account_number`, `customer_id`, `balance`, and `created_at`.

Important rules:

- `balance` is the only stored money balance.
- `NUMERIC(14, 2)` is used instead of float.
- Balance cannot be negative.
- Account numbers are unique.
- Account 1 is the “hot account” used by concurrency demos.

Seed balances are:

| Account | Balance |
|---|---:|
| 1 | 10000.00 |
| 2 | 45000.00 |
| 3 | 75000.00 |
| 4 | 25000.50 |
| 5 | 100000.00 |
| 6 | 18500.75 |
| 7 | 62000.00 |
| 8 | 33000.25 |

Keep these values synchronized with `SEED_BALANCES` in `backend/app/services/simulation.py`.

### transactions

Fields include `transaction_id`, sender and receiver account IDs, amount, status, failure reason, and created_at.

Rules:

- Status is `SUCCESS` or `FAILED`.
- Sender and receiver must be different.
- Amount must be positive.
- Foreign keys use `ON DELETE RESTRICT`.
- Successful rows are normally written by the debit trigger.
- Failed transfers are written by `transfer_money()`.

## Core transfer architecture

Fixed transfer flow:

1. Acquire in-process locks for both account IDs in ascending ID order.
2. Call PostgreSQL function `transfer_money(sender, receiver, amount)`.
3. The function locks both account rows in ascending account-ID order using `SELECT ... FOR UPDATE`.
4. It verifies funds against the locked sender balance.
5. It sets transaction-local custom GUC values.
6. It debits the sender.
7. The debit trigger inserts a `SUCCESS` transaction row.
8. It credits the receiver.
9. The caller commits when the database connection context exits.

The account mutex and database row locks both protect transfers. Row locking is the cross-worker/cross-process safety net.

For failed transfers, `transfer_money()` commits the transaction and writes a `FAILED` history row when both accounts and the amount are valid. Application code must not raise inside the database context for a failed result, or the failed history row will roll back.

## Broken mode

`backend/app/services/transfer_broken.py` is intentionally incorrect demo code. It must never be reused as a real-money implementation.

Broken behavior:

- Reads balances with ordinary `SELECT`
- Has no `FOR UPDATE`
- Sleeps to widen the race window
- Calculates absolute balances from stale reads
- Uses separate autocommit `UPDATE` statements
- Has no mutex
- Has no stored procedure
- Does not set trigger context, so no transaction history row is written

This demonstrates lost updates and non-atomic debit/credit operations.

## API surface

All application routes are under `/api`.

### Customers

- `GET /api/customers`
- `POST /api/customers`
- `GET /api/customers/{customer_id}`

### Accounts

- `GET /api/accounts`
- `POST /api/accounts`
- `GET /api/accounts/{account_id}`
- `GET /api/accounts/{account_id}/statement`

Statement parameters:

- `from`: inclusive UTC timestamp
- `to`: exclusive UTC timestamp

### Transfers

- `POST /api/transfers`
- `GET /api/transactions`

Example transfer request:

```json
{
  "sender_id": 1,
  "receiver_id": 2,
  "amount": "100.00",
  "mode": "fixed"
}
```

Transfer mode is `fixed` or `broken`. `fixed` uses both mutex and stored procedure protection.

Money is represented as decimal strings over the HTTP boundary, not JavaScript or JSON floats.

### Concurrency simulation

- `POST /api/simulation/run`
- `POST /api/simulation/reset`

Simulation modes:

- `broken`: intentionally buggy implementation
- `fixed`: mutex plus stored procedure
- `db_only`: stored procedure without the in-process mutex

Simulation scenarios:

- `same_account_contention`
- `random_mix`

Limits:

- 1–50 threads
- 1–20 transfers per thread
- Maximum 500 total transfers
- Amount `0.01`–`10000.00`, at most two decimal places

The simulation barrier starts workers together. It computes expected balances independently, compares them with actual database balances, and reports discrepancies and money created/destroyed.

Reset restores seed balances and deletes API/simulation transactions in the range `1000 <= transaction_id < 1000000000`. It preserves seed history and higher reserved IDs.

## Frontend

The frontend is plain HTML/CSS/JavaScript served directly by FastAPI. It has no build step or external dependencies.

Pages:

- Dashboard
- New Transfer
- Concurrency Demo
- Statements

Navigation uses URL hashes such as `#/demo`. `frontend/js/app.js` dynamically imports page modules.

Frontend safety and conventions:

- No `innerHTML`, `insertAdjacentHTML`, or `document.write`
- API values are placed through DOM text nodes and attributes
- Money is carried as decimal strings and converted to integer cents for calculations using `BigInt`
- Chart widths are the only UI values that use numbers
- Dates are normalized as UTC
- API failures become readable `ApiError` objects
- Navigations ignore stale responses from pages the user has already left

The UI is included only for learning/demo purposes. Keep API contract behavior and test coverage when changing it.

## Error responses

FastAPI generally returns:

```json
{
  "error": {
    "code": "transfer_failed",
    "message": "Insufficient funds",
    "transaction_id": 1000
  }
}
```

Validation errors use `422` and contain a `details` list. Database availability and pool timeout failures use `503`.

## Testing behavior

The test suite includes:

- Customer and account CRUD
- Transfer success and insufficient-funds failures
- Lost-update demonstration
- Fixed and `db_only` concurrency correctness
- Insufficient-funds concurrency
- Index seed/drop/create/search behavior
- Report and statement behavior
- Static frontend structure and safety

Tests reset seed state automatically. Running tests deletes bulk-demo rows with `transaction_id >= 1000`, including bulk demo rows. Seed bulk data again after tests if the index UI is needed.

## Known implementation boundaries

- The account mutex is process-local and is not a distributed lock.
- Uvicorn must run with one worker for the mutex demo.
- Broken mode is intentionally unsafe.
- Bulk-demo history is not reflected in account balances.
- `/api/accounts/{id}/statement` has no server-side limit. The frontend mitigates large result sets by showing only the newest 500 rows.
- The test suite requires PostgreSQL and cannot run as an isolated mocked unit test alone.
- The project has no Docker configuration.

## Change guidelines for another AI

Before changing code:

1. Read `README.md` and `DECISIONS.md`.
2. Identify whether the change is database, API, simulation, or frontend related.
3. Keep money values in `NUMERIC`/`Decimal`; never introduce float calculations for balances or transfer amounts.
4. Preserve database constraints and atomic transfer behavior.
5. Do not modify `transfer_broken.py` into a production-safe implementation unless the user explicitly asks to remove or replace the demo.
6. Keep the SQL trigger and stored procedure compatible with the fixed transfer flow.
7. Keep `SEED_BALANCES` synchronized with `db/04_seed.sql`.
8. Preserve UTC handling and exclusive `to` date semantics.
9. Add focused pytest coverage against the real database.
10. For frontend changes, avoid unsafe HTML sinks and ES module MIME regressions.
11. Run the smallest relevant test command, then the full backend suite if the change is cross-cutting.
