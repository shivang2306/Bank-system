-- 3NF schema for the bank transfer system.
-- The only stored balance is accounts.balance. Statements are derived by
-- joining transactions to accounts and customers. Nothing here stores a
-- customer-level balance or a running total.

CREATE TABLE customers (
    customer_id  BIGINT GENERATED ALWAYS AS IDENTITY,
    full_name    TEXT NOT NULL,
    email        TEXT NOT NULL,
    phone        TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pk_customers PRIMARY KEY (customer_id),
    CONSTRAINT uq_customers_email UNIQUE (email)
);

CREATE TABLE accounts (
    account_id     BIGINT GENERATED ALWAYS AS IDENTITY,
    account_number TEXT NOT NULL,
    customer_id    BIGINT NOT NULL,
    balance        NUMERIC(14, 2) NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pk_accounts PRIMARY KEY (account_id),
    CONSTRAINT uq_accounts_account_number UNIQUE (account_number),
    CONSTRAINT fk_accounts_customer
        FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_accounts_balance_nonnegative CHECK (balance >= 0)
);

-- FK lookup: "all accounts for this customer".
CREATE INDEX idx_accounts_customer_id ON accounts (customer_id);

CREATE TABLE transactions (
    transaction_id       BIGINT GENERATED ALWAYS AS IDENTITY,
    sender_account_id    BIGINT NOT NULL,
    receiver_account_id  BIGINT NOT NULL,
    amount               NUMERIC(14, 2) NOT NULL,
    status               TEXT NOT NULL,
    failure_reason       TEXT,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pk_transactions PRIMARY KEY (transaction_id),
    CONSTRAINT fk_transactions_sender
        FOREIGN KEY (sender_account_id) REFERENCES accounts (account_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_transactions_receiver
        FOREIGN KEY (receiver_account_id) REFERENCES accounts (account_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_transactions_amount_positive CHECK (amount > 0),
    CONSTRAINT ck_transactions_status CHECK (status IN ('SUCCESS', 'FAILED')),
    CONSTRAINT ck_transactions_distinct_accounts
        CHECK (sender_account_id <> receiver_account_id)
);

-- FK lookups: statement for one account (as sender, and as receiver).
CREATE INDEX idx_transactions_sender_account_id
    ON transactions (sender_account_id);

CREATE INDEX idx_transactions_receiver_account_id
    ON transactions (receiver_account_id);

-- History and statement filters are range scans on created_at.
CREATE INDEX idx_transactions_created_at ON transactions (created_at);

COMMENT ON TABLE accounts IS
    'Only stored balance in the database. Do not add a balance column anywhere else.';

COMMENT ON COLUMN accounts.balance IS
    'Current balance. NUMERIC so money is exact. Check constraint rejects a negative balance.';

COMMENT ON COLUMN transactions.failure_reason IS
    'NULL for SUCCESS. A short safe message for FAILED. Never a raw database error.';
