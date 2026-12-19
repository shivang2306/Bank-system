-- Automatic SUCCESS logging.
-- transfer_money sets two transaction-local keys before it debits:
--   app.transfer_receiver  the account being credited
--   app.transfer_amount    the amount being moved
-- and reads back:
--   app.transfer_txn_id    the id this trigger inserts
-- The trigger fires only when a balance goes down (the debit). A credit does
-- not look like a transfer, so it is ignored.
-- Broken mode updates balances with ordinary SQL and does not set those keys.
-- Missing context is a no-op: no insert, no error.

CREATE OR REPLACE FUNCTION log_successful_transfer()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_receiver_text TEXT;
    v_amount_text   TEXT;
    v_receiver_id   BIGINT;
    v_amount        NUMERIC(14, 2);
    v_txn_id        BIGINT;
BEGIN
    -- WHEN (OLD.balance > NEW.balance) already limits us to debits.
    -- Keep the same test here so the function is safe if the trigger is recreated.
    IF NEW.balance >= OLD.balance THEN
        RETURN NEW;
    END IF;

    -- missing_ok = true: an unset custom GUC returns NULL instead of raising.
    -- Broken mode leaves the keys unset. That must not insert a row and must
    -- not abort the balance update.
    v_receiver_text := current_setting('app.transfer_receiver', true);
    v_amount_text := current_setting('app.transfer_amount', true);

    IF v_receiver_text IS NULL OR btrim(v_receiver_text) = ''
       OR v_amount_text IS NULL OR btrim(v_amount_text) = ''
    THEN
        RETURN NEW;
    END IF;

    v_receiver_id := btrim(v_receiver_text)::bigint;
    v_amount := btrim(v_amount_text)::numeric;

    -- Only a debit of exactly the declared transfer amount is a success row.
    -- A direct balance tweak in a transaction that happened to leave context
    -- set will not be written up as a different amount.
    IF (OLD.balance - NEW.balance) <> v_amount THEN
        RETURN NEW;
    END IF;

    IF v_receiver_id = NEW.account_id THEN
        RETURN NEW;
    END IF;

    INSERT INTO transactions (
        sender_account_id,
        receiver_account_id,
        amount,
        status,
        failure_reason
    ) VALUES (
        NEW.account_id,
        v_receiver_id,
        v_amount,
        'SUCCESS',
        NULL
    )
    RETURNING transaction_id INTO v_txn_id;

    -- transfer_money reads this after the debit. is_local = true.
    PERFORM set_config('app.transfer_txn_id', v_txn_id::text, true);

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_accounts_log_debit ON accounts;

CREATE TRIGGER trg_accounts_log_debit
AFTER UPDATE OF balance ON accounts
FOR EACH ROW
WHEN (OLD.balance > NEW.balance)
EXECUTE FUNCTION log_successful_transfer();

COMMENT ON FUNCTION log_successful_transfer() IS
    'Inserts the SUCCESS transaction row for a debit performed by transfer_money. Does nothing when app.transfer_receiver / app.transfer_amount are unset (broken mode).';
