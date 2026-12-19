CREATE TABLE IF NOT EXISTS credentials (
    customer_id   BIGINT PRIMARY KEY REFERENCES customers(customer_id) ON DELETE CASCADE,
    password_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    role        TEXT NOT NULL DEFAULT 'customer',
    customer_id BIGINT REFERENCES customers(customer_id) ON DELETE CASCADE,
    expires_at  TIMESTAMPTZ NOT NULL
);

ALTER TABLE sessions
    ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'customer';

ALTER TABLE sessions
    ALTER COLUMN customer_id DROP NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'sessions'::regclass
          AND conname = 'sessions_role_check'
    ) THEN
        ALTER TABLE sessions
            ADD CONSTRAINT sessions_role_check
            CHECK (role IN ('customer', 'admin'));
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'sessions'::regclass
          AND conname = 'sessions_role_customer_check'
    ) THEN
        ALTER TABLE sessions
            ADD CONSTRAINT sessions_role_customer_check
            CHECK (
                (role = 'customer' AND customer_id IS NOT NULL)
                OR (role = 'admin' AND customer_id IS NULL)
            );
    END IF;
END
$$;

CREATE INDEX IF NOT EXISTS sessions_expires_at_idx ON sessions (expires_at);
