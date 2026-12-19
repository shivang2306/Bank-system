# Bank Transfer System

Postgres + FastAPI, run locally.

## Setup

1. Install PostgreSQL 15 or newer and Python 3.11+.
2. Create the role and database (once):
   ```
   psql -U postgres -c "CREATE ROLE bank LOGIN PASSWORD 'bank'" -c "CREATE DATABASE bank OWNER bank"
   ```
3. Copy `.env.example` to `.env`, set your local Postgres values, and set
   `COOKIE_SECURE=false` for local HTTP only. Keep it `true` in production.
4. Install dependencies: `pip install -r backend/requirements.txt`
5. Create schema and seed data: `python scripts/init_db.py` (`--reset` rebuilds it).
   Existing databases receive the auth migration on application startup without a reset.

## Run

```
cd backend
uvicorn app.main:app --port 8000 --workers 1
```

Single worker on purpose: the in-process account locks do not span workers.

- App (UI): http://localhost:8000/
- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/api/health

## Login and access

The shared `/api/auth/login` flow accepts role `customer` or `admin`. Customer accounts can
read their own profile, accounts, statements, and transaction history, and make fixed-mode
transfers. Transfers accept the sender's owned account ID and a recipient account number; the
recipient may be any existing account. Customer responses do not include recipient details.
Admin sessions can access the full demo data, create accounts/customers, run/reset simulations,
and use broken-mode transfers.

Admin login is disabled unless both `ADMIN_EMAIL` and `ADMIN_PASSWORD` are configured. There is
no default admin password. `COOKIE_SECURE` defaults to `true`; set it to `false` only in the local
`.env` when serving over plain HTTP.

To set one password for all existing customers, run `python scripts/set_customer_passwords.py`.
Set `CUSTOMER_PASSWORD` in the environment or local `.env`, or enter a password twice at the
prompt. The script requires at least 12 characters, only upserts password hashes, and applies the
auth migration; it does not reset or delete data.

Admins can use **Add customer** to create a customer and their first account in one database
transaction. Set `CUSTOMER_PASSWORD` in the service environment first; the new customer receives
that shared password. Duplicate emails and account numbers are rejected, and a failed creation
leaves no customer, credential, or account behind.

### Deploying/updating on Render

1. In the Render Postgres dashboard, copy the **Internal Database URL**. Set it as `DATABASE_URL`
   in the web service's environment. This lets the service and setup script reach the same DB.
2. Set `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and `CUSTOMER_PASSWORD` in the web service environment.
   Leave the admin values unset to disable admin login. Set `COOKIE_SECURE=true` (or omit it; the
   default is true). Keep `CUSTOMER_PASSWORD` private; it is used for existing and newly added
   customer accounts.
3. Deploy the service. Startup applies the idempotent auth migration to the existing database;
   no `--reset` or schema rebuild is needed.
4. Open the web service's Shell. From the project root (the directory containing `scripts/`), run:
   `python scripts/set_customer_passwords.py`
5. The script reads `CUSTOMER_PASSWORD` from the service environment and applies its hash to all
   existing customer accounts. If the variable was not configured, it prompts twice for a password
   instead. It prints only the number of updated customers.

Do not run `scripts/init_db.py --reset` against a database containing data you need to keep.

## Tests

Tests use the real database and restore the seed state before each test.

```
cd backend
pytest
```

## Concurrency demo (Phase 3)

`POST /api/transfers` accepts `"mode": "fixed"` (mutex + stored procedure) for customers and
admins. `"broken"` is admin-only and intentionally buggy, for the concurrency demonstration.

```
curl -X POST localhost:8000/api/simulation/run -H 'Content-Type: application/json' \
  -d '{"mode":"broken","num_threads":10,"transfers_per_thread":5,"amount":"10.00","scenario":"same_account_contention"}'
curl -X POST localhost:8000/api/simulation/reset
```

Modes: `broken`, `fixed`, `db_only` (mutex off, stored procedure on).
Scenarios: `same_account_contention`, `random_mix`. See `DECISIONS.md` for the reasoning.

## Frontend (Phase 5)

Plain HTML, CSS and JavaScript in `frontend/`, served by the backend at `/`. No build step, no
Node, no external libraries. Pages: Dashboard, New Transfer, Concurrency Demo ("Broken vs
Fixed", with **Run Both**) and Statements.
