-- Seed data. Balances below are the current snapshot. The historical
-- transactions are past activity already reflected in those balances; this
-- script does not replay them through transfer_money.
--
-- HOT ACCOUNT: account_id = 1, account_number ACC00000001, balance 10000.00.
-- Race demos should hammer this account.
--
-- SEED THRESHOLD: transaction_id < 1000 are historical seed rows.
-- The sequence is set so the next insert (transfer_money or a simulation)
-- receives transaction_id 1000. A later reset deletes WHERE transaction_id >= 1000
-- and leaves these seed rows in place.
-- Live SUCCESS rows are written by trg_accounts_log_debit. These INSERTs are
-- the historical exception, not the application path.

INSERT INTO customers (customer_id, full_name, email, phone) OVERRIDING SYSTEM VALUE
VALUES
    (1, 'Priya Sharma',  'priya.sharma@example.com',  '+91-9845011111'),
    (2, 'Arjun Mehta',   'arjun.mehta@example.com',   '+91-9845022222'),
    (3, 'Neha Kapoor',   'neha.kapoor@example.com',   '+91-9845033333'),
    (4, 'Rohan Iyer',    'rohan.iyer@example.com',    '+91-9845044444'),
    (5, 'Ananya Reddy',  'ananya.reddy@example.com',  '+91-9845055555');

SELECT setval(
    pg_get_serial_sequence('customers', 'customer_id'),
    (SELECT MAX(customer_id) FROM customers)
);

INSERT INTO accounts (account_id, account_number, customer_id, balance) OVERRIDING SYSTEM VALUE
VALUES
    -- HOT ACCOUNT for the race demo. Balance is exactly 10000.00.
    (1, 'ACC00000001', 1, 10000.00),
    (2, 'ACC00000002', 1, 45000.00),
    (3, 'ACC00000003', 2, 75000.00),
    (4, 'ACC00000004', 3, 25000.50),
    (5, 'ACC00000005', 3, 100000.00),
    (6, 'ACC00000006', 4, 18500.75),
    (7, 'ACC00000007', 5, 62000.00),
    (8, 'ACC00000008', 5, 33000.25);

SELECT setval(
    pg_get_serial_sequence('accounts', 'account_id'),
    (SELECT MAX(account_id) FROM accounts)
);

-- Ids 1..6 are seed. All are below the threshold of 1000.
INSERT INTO transactions (
    transaction_id,
    sender_account_id,
    receiver_account_id,
    amount,
    status,
    failure_reason,
    created_at
) OVERRIDING SYSTEM VALUE
VALUES
    (1, 2, 3, 2500.00, 'SUCCESS', NULL,
        now() - INTERVAL '12 days'),
    (2, 5, 1,  800.00, 'SUCCESS', NULL,
        now() - INTERVAL '9 days'),
    (3, 4, 6,  150.25, 'SUCCESS', NULL,
        now() - INTERVAL '6 days'),
    (4, 7, 8,  500.00, 'SUCCESS', NULL,
        now() - INTERVAL '4 days'),
    (5, 3, 4, 20000.00, 'FAILED', 'Insufficient funds',
        now() - INTERVAL '2 days'),
    (6, 8, 2,   75.50, 'SUCCESS', NULL,
        now() - INTERVAL '1 day');

-- Next nextval() returns 1000. Seed rows stay transaction_id < 1000.
SELECT setval(pg_get_serial_sequence('transactions', 'transaction_id'), 999);
