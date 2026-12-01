-- Step 4 tables: the manager's corrections, the published order (idempotency key store + day), the outbox.
-- A manager's correction of tomorrow's quantity (before 20:00). Every correction is kept (the model can learn
-- from them); the latest one per store x day x category is applied when the order is published.
CREATE TABLE corrections (
    correction_id bigserial PRIMARY KEY,
    store_id      text NOT NULL,
    day           date NOT NULL,                             -- the delivery day
    category      text NOT NULL CHECK (category IN ('bread', 'fruit_veg', 'dairy')),
    quantity      int  NOT NULL CHECK (quantity >= 0),
    reason        text NOT NULL DEFAULT '',
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- The order that left for the supplier: ONE per store x day (the idempotency key). A second publish finds the row
-- and sends nothing.
CREATE TABLE published_orders (
    store_id      text NOT NULL,
    day           date NOT NULL,
    source        text NOT NULL CHECK (source IN ('model', 'fallback')),
    reason        text NOT NULL DEFAULT '',                  -- why the fallback (the pipeline's last message)
    lines         jsonb NOT NULL,                            -- [{category, quantity, model, fallback, corrected}]
    trigger       text NOT NULL,                             -- 'schedule' (20:00) or 'manual'
    published_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (store_id, day)
);

-- The outbox: written in the SAME transaction as published_orders; the relay moves it to the queue.
CREATE TABLE outbox (
    id            bigserial PRIMARY KEY,
    key           text NOT NULL UNIQUE,                      -- 'S1:2026-11-07'
    payload       jsonb NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    sent_at       timestamptz                                -- NULL until it is in the queue
);
CREATE INDEX outbox_unsent ON outbox (id) WHERE sent_at IS NULL;
