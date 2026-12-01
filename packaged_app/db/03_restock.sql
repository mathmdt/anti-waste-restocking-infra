-- Our tables, created after the course's 01_schema.sql and 02_seed.sql (same empty-volume init).
-- The generator fills order_lines and daily_stock; nothing else writes them.

-- The fresh products inside each real order (generated, seeded: see generator/generate.py).
CREATE TABLE order_lines (
    order_id    text NOT NULL REFERENCES orders ON DELETE CASCADE,
    line_no     int  NOT NULL,
    store_id    text NOT NULL,                           -- S1, S2, S3 (the customer's store)
    day         date NOT NULL,                           -- the order's day
    category    text NOT NULL CHECK (category IN ('bread', 'fruit_veg', 'dairy')),
    product_id  text NOT NULL,                           -- P-0123 (world/data/products.json)
    qty         int  NOT NULL CHECK (qty > 0),
    unit_price  numeric(8, 2) NOT NULL CHECK (unit_price > 0),
    PRIMARY KEY (order_id, line_no)
);
CREATE INDEX order_lines_by_day ON order_lines (store_id, day, category);

-- One row per store x day x category: what was delivered that morning, sold, thrown, missing.
-- demand = sold + missing (missing > 0 only on stock-out days, which are the "missing item" ticket days).
CREATE TABLE daily_stock (
    store_id     text NOT NULL,
    day          date NOT NULL,
    category     text NOT NULL CHECK (category IN ('bread', 'fruit_veg', 'dairy')),
    demand       int  NOT NULL CHECK (demand >= 0),
    sold         int  NOT NULL CHECK (sold >= 0),
    delivered    int  NOT NULL CHECK (delivered >= 0),
    evening_stock int NOT NULL CHECK (evening_stock >= 0),   -- delivered - sold, left on the shelf at closing
    thrown       int  NOT NULL CHECK (thrown >= 0),          -- units of this batch thrown at expiry
    missing      int  NOT NULL CHECK (missing >= 0),         -- units asked for and not available
    expiry_day   date NOT NULL,                              -- the batch's expiry (shelf life from config)
    PRIMARY KEY (store_id, day, category)
);

-- One row per run of the 18:30 DAG: what the dashboard shows (status, failed step, duration).
CREATE TABLE pipeline_runs (
    run_id        bigserial PRIMARY KEY,
    business_day  date NOT NULL,                             -- the evening of the run; orders are for the next day
    trigger       text NOT NULL,                             -- 'schedule' (18:30) or 'manual'
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz,
    status        text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'success', 'failed')),
    failed_step   text,
    message       text
);

-- The pipeline's suggestion for the next day, one row per store x category. restock reads it at 20:00.
CREATE TABLE suggested_orders (
    store_id        text NOT NULL,
    day             date NOT NULL,                           -- the delivery day (business_day + 1)
    category        text NOT NULL CHECK (category IN ('bread', 'fruit_veg', 'dairy')),
    quantity        int  NOT NULL CHECK (quantity >= 0),
    usual           numeric(8, 1) NOT NULL,                  -- fallback: mean of the same weekday, last 4 weeks
    critical_ratio  numeric(4, 3) NOT NULL,
    status          text NOT NULL CHECK (status IN ('ready')),
    run_id          bigint NOT NULL REFERENCES pipeline_runs,
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (store_id, day, category)
);
