-- transfer_money: one atomic debit + credit.
-- Called explicitly by the application: SELECT * FROM transfer_money(sender, receiver, amount);
-- SUCCESS history rows are NOT inserted here. The debit UPDATE fires
-- trg_accounts_log_debit, which inserts the SUCCESS row. This function only
-- inserts a row in the EXCEPTION handler, and that row is always FAILED.
-- That is the one place this function writes the transactions table.

DO $$
BEGIN
    CREATE TYPE transfer_result AS (
        status          TEXT,
        transaction_id  BIGINT,
        message         TEXT
    );
EXCEPTION
    WHEN duplicate_object THEN
        NULL;
END
$$;

CREATE OR REPLACE FUNCTION transfer_money(
    p_sender_id   BIGINT,
    p_receiver_id BIGINT,
    p_amount      NUMERIC
) RETURNS transfer_result
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_low_id          BIGINT;
    v_high_id         BIGINT;
    v_low_balance     NUMERIC(14, 2);
    v_high_balance    NUMERIC(14, 2);
    v_sender_balance  NUMERIC(14, 2);
    v_txn_text        TEXT;
    v_txn_id          BIGINT;
    v_sqlstate        TEXT;
    v_raw             TEXT;
    v_message         TEXT;
    v_result          transfer_result;
BEGIN
    -- The whole body is one subtransaction. If anything signals an error,
    -- PostgreSQL rolls this block back (both balance updates and the trigger's
    -- SUCCESS insert) and then runs the EXCEPTION handler, which can still
    -- commit a FAILED row in the caller's transaction.

    -- Step 1. Reject arguments that can never be a legal transfer.
    -- These messages are written by us (ERRCODE P0001). The handler returns
    -- them as-is. Any other SQLSTATE is replaced with a generic message so a
    -- raw database error never reaches the API.
    IF p_sender_id IS NULL OR p_receiver_id IS NULL THEN
        RAISE EXCEPTION 'Sender and receiver are required'
            USING ERRCODE = 'P0001';
    END IF;

    IF p_sender_id = p_receiver_id THEN
        RAISE EXCEPTION 'Sender and receiver must be different accounts'
            USING ERRCODE = 'P0001';
    END IF;

    IF p_amount IS NULL OR p_amount <= 0 THEN
        RAISE EXCEPTION 'Amount must be greater than zero'
            USING ERRCODE = 'P0001';
    END IF;

    -- NUMERIC(14,2) ceiling. A larger value cannot be stored on the FAILED row either.
    IF p_amount > 999999999999.99 THEN
        RAISE EXCEPTION 'Amount exceeds the allowed maximum'
            USING ERRCODE = 'P0001';
    END IF;

    -- Step 2. Lock BOTH account rows, lower account_id first.
    -- Two transfers that touch the same pair in opposite directions (A->B and
    -- B->A) must take locks in the same order. Otherwise each holds the lock
    -- the other needs and both wait forever (deadlock).
    -- SELECT ... WHERE account_id IN (a, b) does not promise that order, so
    -- this is two statements on purpose.
    IF p_sender_id < p_receiver_id THEN
        v_low_id := p_sender_id;
        v_high_id := p_receiver_id;
    ELSE
        v_low_id := p_receiver_id;
        v_high_id := p_sender_id;
    END IF;

    SELECT balance
      INTO v_low_balance
      FROM accounts
     WHERE account_id = v_low_id
       FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Account % does not exist', v_low_id
            USING ERRCODE = 'P0001';
    END IF;

    SELECT balance
      INTO v_high_balance
      FROM accounts
     WHERE account_id = v_high_id
       FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Account % does not exist', v_high_id
            USING ERRCODE = 'P0001';
    END IF;

    -- FOR UPDATE holds the row locks until this transaction ends, so the
    -- balance just read cannot be changed by a concurrent transfer before we
    -- write it. That is the DBMS-level fix for the lost-update race.

    -- Step 3. Funds check against the locked sender balance.
    IF p_sender_id = v_low_id THEN
        v_sender_balance := v_low_balance;
    ELSE
        v_sender_balance := v_high_balance;
    END IF;

    IF v_sender_balance < p_amount THEN
        RAISE EXCEPTION 'Insufficient funds'
            USING ERRCODE = 'P0001';
    END IF;

    -- Step 4. Publish receiver and amount for the debit trigger, then move money.
    -- set_config(..., true) is SET LOCAL: it lasts for this transaction only.
    -- A later broken-mode UPDATE in a new transaction will not see these values,
    -- so that UPDATE will not be logged as a transfer.
    -- The third key is cleared first so we cannot read a stale id.
    PERFORM set_config('app.transfer_txn_id', '', true);
    PERFORM set_config('app.transfer_receiver', p_receiver_id::text, true);
    PERFORM set_config('app.transfer_amount', p_amount::text, true);

    -- Debit first. This is the UPDATE that decreases a balance, so the trigger
    -- inserts the SUCCESS row and stores its id in app.transfer_txn_id.
    UPDATE accounts
       SET balance = balance - p_amount
     WHERE account_id = p_sender_id;

    -- Credit increases a balance, so the debit trigger's WHEN clause does not fire.
    UPDATE accounts
       SET balance = balance + p_amount
     WHERE account_id = p_receiver_id;

    -- Step 5. The trigger must have recorded the success. If it did not, fail
    -- the block so both balance changes roll back. We do not insert SUCCESS here.
    v_txn_text := current_setting('app.transfer_txn_id', true);
    IF v_txn_text IS NULL OR btrim(v_txn_text) = '' THEN
        RAISE EXCEPTION 'Transfer could not be completed'
            USING ERRCODE = 'P0001';
    END IF;

    v_txn_id := v_txn_text::bigint;

    -- Clear the context before returning. A second debit in this same
    -- transaction must not reuse this receiver and amount.
    PERFORM set_config('app.transfer_receiver', '', true);
    PERFORM set_config('app.transfer_amount', '', true);
    PERFORM set_config('app.transfer_txn_id', '', true);

    v_result.status := 'SUCCESS';
    v_result.transaction_id := v_txn_id;
    v_result.message := 'Transfer completed';
    RETURN v_result;

EXCEPTION
    WHEN OTHERS THEN
        -- Money movement is already undone. Variable values from before the
        -- error are still visible; database changes from this block are not.
        GET STACKED DIAGNOSTICS
            v_sqlstate = RETURNED_SQLSTATE,
            v_raw = MESSAGE_TEXT;

        IF v_sqlstate = 'P0001' THEN
            v_message := v_raw;
        ELSE
            v_message := 'Transfer could not be completed';
        END IF;

        -- Subtransaction abort clears SET LOCAL. Blank the keys anyway so a
        -- caller that keeps this transaction open cannot trip the trigger.
        PERFORM set_config('app.transfer_receiver', '', true);
        PERFORM set_config('app.transfer_amount', '', true);
        PERFORM set_config('app.transfer_txn_id', '', true);

        -- Step 6. Record the failed attempt when a row is legally insertable.
        -- Same-account, non-positive amount, or a missing account cannot be
        -- stored: the CHECK and foreign keys would reject the insert. Those
        -- cases still return FAILED, with a null transaction_id.
        -- This INSERT is the only statement in this function that writes
        -- transactions, and the status is always FAILED.
        v_txn_id := NULL;

        IF p_amount IS NOT NULL
           AND p_amount > 0
           AND p_amount <= 999999999999.99
           AND p_sender_id IS NOT NULL
           AND p_receiver_id IS NOT NULL
           AND p_sender_id <> p_receiver_id
           AND EXISTS (SELECT 1 FROM accounts WHERE account_id = p_sender_id)
           AND EXISTS (SELECT 1 FROM accounts WHERE account_id = p_receiver_id)
        THEN
            BEGIN
                INSERT INTO transactions (
                    sender_account_id,
                    receiver_account_id,
                    amount,
                    status,
                    failure_reason
                ) VALUES (
                    p_sender_id,
                    p_receiver_id,
                    p_amount,
                    'FAILED',
                    v_message
                )
                RETURNING transaction_id INTO v_txn_id;
            EXCEPTION
                WHEN OTHERS THEN
                    -- Logging must not surface a raw error either.
                    v_txn_id := NULL;
                    v_message := 'Transfer could not be completed';
            END;
        END IF;

        v_result.status := 'FAILED';
        v_result.transaction_id := v_txn_id;
        v_result.message := v_message;
        RETURN v_result;
END;
$$;

COMMENT ON FUNCTION transfer_money(BIGINT, BIGINT, NUMERIC) IS
    'Atomically debit p_sender_id and credit p_receiver_id. Locks rows in account_id order. SUCCESS history is inserted by trg_accounts_log_debit; this function inserts only FAILED rows.';
