# Decisions (Phase 3: concurrency)

## Three transfer modes
| Mode | Mutex | Stored procedure (row locks) | Result |
|---|---|---|---|
| `broken` | no | no (plain SELECT, delayed UPDATEs) | lost updates, intentionally |
| `fixed` | yes (`locks.py`) | yes | correct |
| `db_only` | **bypassed** | yes | correct |

`db_only` is the viva answer to "what if the mutex is bypassed?": `transfer_money()` does
`SELECT ... FOR UPDATE` on both rows (lower `account_id` first), so the database alone
serialises conflicting transfers. The mutex is an extra application layer, not the only defence.
`db_only` exists in the simulation only; `POST /api/transfers` accepts `fixed` and `broken`.

## Mutex (`locks.py`)
- One `threading.Lock` per `account_id` in a dict; a global guard lock protects creation.
- Both accounts are locked in ascending id order, released in `finally`. A single global order
  makes a circular wait (A->B vs B->A) impossible, so no deadlock.
- A 30 s acquire timeout (`LOCK_TIMEOUT_S`) turns a stuck holder into a clean 503.
- The commit happens inside the critical section (the DB connection block exits before the
  mutex is released), so the next thread sees the committed balance.
- In-process only: uvicorn runs with `--workers 1`. Several workers would each have their own
  locks; the DB row locks would still keep balances correct.

## Broken mode (`transfer_broken.py`)
- Reads sender and receiver balances with plain SELECTs, sleeps `BROKEN_DELAY_MS`, then writes
  absolute values computed from the stale read, as two autocommit UPDATEs.
- Writes **no** `transactions` rows. The debit trigger needs context that only
  `transfer_money()` sets, so the UPDATEs are silent no-ops for logging (no trigger errors, no
  bogus rows). Side effect: broken transfers are absent from statements. That is part of the bug.
- Autocommit is switched on per pooled connection and switched back off in `finally`, so other
  requests never inherit it.
- Default delay stays at **50 ms**. Measured: discrepancy in 40/40 runs with 2, 5 and 10
  threads, so no tuning was needed.

## Simulation
- Threads are released together by a `threading.Barrier`; connections are taken after the
  barrier so the barrier cannot deadlock against pool exhaustion.
- **Expected balances** = an ideal sequential run of the planned transfers (only those that can
  logically succeed). **Actual** = database after the run. Any difference is a lost update.
- `same_account_contention`: account 1 (hot, 10000.00) sends to account 2 every time.
- `random_mix`: random pairs, but planned debits per account never exceed its starting balance,
  so every planned transfer can succeed in any order and the expected result is deterministic.
  Slots with no capacity left are reported as `transfers_skipped`.
- `integrity_ok` requires: total money conserved, hot account == initial - successful debits
  + credits (as reported by the threads), zero per-account discrepancy, and success count equal
  to the expected count.
- In pure contention all broken threads read the same stale values, so they write identical
  values and the **total** can stay equal while the **per-account** balances are wrong
  (hot ends at 9940.00 instead of 9500.00, account 2 mirrors it). `random_mix` shows the total
  drifting too (money created or destroyed): 39 of 40 measured runs. This is why the check is
  per account and not only on the total.
- One simulation or reset at a time (non-blocking lock, 409 otherwise): two at once would make
  "expected" meaningless.
- Bounds: 1-50 threads, 1-20 transfers per thread, at most 500 transfers in total, amount
  0.01-10000.00 with 2 decimals. The pool allows 40 connections (up to 50 threads simply queue).

## Reset
`POST /api/simulation/reset` restores the 8 seed balances and deletes every transaction with
`transaction_id` 1000 to 999,999,999 (seed history is ids 1-6; Phase 4 bulk rows start at
1,000,000,000 and are kept). This also removes transfers made through the API, since they
share that id range. Balances of accounts created later are untouched.
`SEED_BALANCES` in `services/simulation.py` mirrors `db/04_seed.sql`; keep them in sync.

## Tests that carry the proof (`tests/test_concurrency.py`)
- (a) broken: 5 runs of 10 threads; at least one run must show a discrepancy. Measured 40/40,
  so the "at least one" assertion has a very large margin.
- (b)/(c) fixed and db_only: 5 runs each, both scenarios, zero discrepancy every time.
  Also stress-tested separately at 50 threads x 10 transfers, 30 runs per scenario, 0 failures.
- (d) insufficient funds under contention: exactly 3 of 10 transfers of 3000.00 succeed from a
  10000.00 account, 7 FAILED rows are logged, hot balance 1000.00. Single-transfer case is in
  `test_transfers.py`.
- (e) total money conserved in every correct mode and scenario.
- The suite was run 5 times in a row: 39 passed each time.

# Decisions (Authentication and ownership)

- Customer and administrator logins use one `sessions` table with a role discriminator and one
  HttpOnly session cookie. Admin login is disabled unless `ADMIN_EMAIL` and `ADMIN_PASSWORD` are
  both configured.
- The cookie uses `SameSite=Strict` and `COOKIE_SECURE=true` by default. Local plain-HTTP
  development sets `COOKIE_SECURE=false` in the developer's ignored `.env`.
- Customer reads are scoped to their own customer ID/account IDs in SQL. Requests for another
  customer's resource return 404. Account creation, simulations, resets, and broken transfers
  require an admin session.
- Customer transfers use their owned sender account ID and a recipient account number resolved
  server-side. The recipient may be any existing account; recipient account details are not
  included in the customer response. Admin transfer requests can keep using `receiver_id`.
- `db/05_auth.sql` is idempotent and runs at app startup and during `scripts/init_db.py`. It
  updates existing databases without a reset. `scripts/set_customer_passwords.py` provisions
  password hashes without deleting or resetting data.
- Admin customer onboarding uses `CUSTOMER_PASSWORD` and inserts the customer, credential hash,
  and required opening account in one transaction. Duplicate unique values fail the transaction;
  the frontend link and API are both admin-only.

# Decisions (Phase 5: frontend)

## Stack and structure
Plain HTML, CSS and vanilla JS ES modules. No React, no Node, no npm, no build step, no CDN, no
fonts or libraries from the network (a test enforces it). The backend serves the folder.
- `index.html` (shell: nav, `<main id="app">`, toast stack), `css/style.css`.
- `js/app.js`: hash router (`#/dashboard`, `#/transfer`, `#/demo`, `#/statements`, `#/addcustomer`).
  Unknown or empty hash is replaced by `#/dashboard`. Pages load with dynamic
  `import()`; a late response from a page the user already left is ignored (navigation token).
- `js/api.js`: relative `/api` URLs, JSON in and out, every failure becomes an `ApiError` with a
  readable message (validation details are joined into the text; network failure says the
  server is unreachable). The parsed error body is kept so the transfer page can show the id of
  the logged FAILED row.
- `js/ui.js`: `el()` builder, toasts, loading helpers, money helpers, tables, bar chart.
- `js/pages/*.js`: one module per page, each exports `render(root, ctx)`.

## Safety rules the code follows
- **No unsafe HTML.** API text only enters the page through `el()`, which uses text nodes and
  `setAttribute`. The JS contains no `innerHTML`, `insertAdjacentHTML` or `document.write`
  (a test greps for them). Checked with a customer named `<img src=x onerror=alert(1)>`: it is
  shown as literal text and no `<img>` element appears.
- **Money is a string end to end.** The API sends strings; the UI adds, subtracts and compares in
  integer cents with `BigInt` and formats with thousands separators for display only. Numbers
  are used in exactly one place: the width of bars in charts.
- **Dates are UTC.** The UI sends explicit `...T00:00:00Z` bounds and prints times as UTC. The
  "to" date in the UI is inclusive and is sent as the next midnight, because the API's `to` is
  exclusive.

## Concurrency demo page (the centerpiece)
- Controls: mode (Broken / Fixed / DB only, each with a one-line description), threads (1-50),
  transfers per thread (1-20), amount, scenario, live "N transfers in total (limit 500)". Inputs
  are validated in the browser with the same bounds as the API before any request is sent.
- Buttons: **Run**, **Run Both** (reset, broken, reset, fixed, then side by side) and a
  prominent red **Reset**. All controls are disabled while a run is active and a status panel
  with a spinner shows the current step.
- Each result card: PASS/FAIL badge, discrepancy (red when not zero, green when zero), money
  before to after, successes against expected, rejected count, duration, expected vs actual vs
  start table, a bar chart, per-thread results, and a plain-language caption.
- **Zoomed bars.** On a real scale a 450 gap on a 45,000 balance is a 1% sliver nobody can see.
  Each account therefore gets its own axis (smallest bar 20% wide, largest 100%; equal values
  are equal bars) and the chart says so in a caption. Exact figures always sit next to the bars.
- Captions are generated from the result, not canned: for broken they name the account and the
  size of the gap, and mention money created or destroyed when the total changed; for fixed
  and db_only they explain the lock mechanism; a broken run with no collision says that it got
  lucky; a failing fixed or db_only run is labelled unexpected.

## Other pages
- Dashboard: customers, accounts, total money, per-customer totals, "hot account" badge on id 1.
- New Transfer: fixed/broken toggle, before/after balances from the response, and for a failure
  the error plus the id of the FAILED history row (or "nothing was changed").
- Statements: account and date range, totals of successful money in and out.

## Backend touch-ups made during this phase
1. **MIME types.** `main.py` pins `.js`, `.mjs` and `.css`. On Windows Python reads MIME types
   from the registry, which can map `.js` to `text/plain`, and browsers then refuse module
   scripts. `/` serves `index.html`, and a refresh on `/#/demo` works because the hash never
   reaches the server.
2. **Timezone-less timestamps.** `from`/`to` on statements and history use `timeutil.as_utc`
   (naive means UTC). Nothing else about the API shape changed; every existing test still passes.
3. **Known gap, not changed:** `GET /api/accounts/{id}/statement` has no `limit`, so with 200,000
   bulk rows a hot account returns a very large JSON body. The UI mitigates by showing the
   newest 500 rows and suggesting a date range. A server-side limit would change an API contract
   that earlier phases and tests rely on, so it is left for a deliberate decision.

## Docker
Docker was removed from the project earlier, so there is no `docker compose up --build`. The app is
started with `uvicorn app.main:app --port 8000 --workers 1` from `backend/`.

## Verification
- `tests/test_frontend.py` (16 tests): every static file is served with the right content type,
  `/` is the shell, `/api` and `/docs` still win over the static mount, every relative module
  import resolves, nothing loads from the network, no unsafe HTML sinks, nav links match routes.
- A headless run outside the repo: jsdom (a DOM implementation, not a browser) loaded the real
  `app.js` and page modules and drove all six pages against the live API: 34 of 34 checks passed,
  including Run Both (broken FAIL, fixed PASS), disabled buttons during runs, validation toasts,
  the seed/drop/create/search cycle with Seq Scan then Index Scan, the XSS probe and zero console
  errors. This proves behaviour and DOM output. It does **not** prove layout, colours,
  responsiveness or animation, which need a look in a real browser.
- Full backend suite: 59 passed, three runs in a row.
