-- Popote's transactional database (lab 2 on): who the customers are, every order, how each delivery
-- went, every complaint. The source of truth: the checkout (`shop`) writes here, one order at a time.
-- Postgres runs this file and 02_seed.sql ONCE, the first time it starts on an empty volume (db_data).
-- ALL DATA IS SYNTHETIC: world/data/customers.json.

CREATE TABLE customers (
    customer_id        text PRIMARY KEY,               -- C-0042
    first_name         text NOT NULL,
    last_name          text NOT NULL,
    district           text NOT NULL,
    home_node          int NOT NULL,                   -- where she lives on the map (world/data/city.json)
    store_id           text NOT NULL,                  -- the store that serves her: S1, S2 or S3
    usual_delivery_min double precision NOT NULL,      -- usual ride time from her store
    signup_date        date NOT NULL
);

CREATE TABLE orders (
    order_id    text PRIMARY KEY,                      -- O-000001 ... (new ones: the sequence below)
    customer_id text NOT NULL REFERENCES customers,
    placed_at   timestamp NOT NULL,
    total_eur   numeric(8, 2) NOT NULL CHECK (total_eur >= 0),
    items       int NOT NULL CHECK (items > 0),
    placed_by   text NOT NULL DEFAULT 'shop'           -- 'history' (the seed) or 'shop' (placed in the lab)
);

CREATE TABLE deliveries (
    order_id      text PRIMARY KEY REFERENCES orders ON DELETE CASCADE,
    promised_min  int NOT NULL,                        -- Popote promises 30 minutes
    delivered_min int                                  -- how long it really took; NULL: not delivered yet
);

CREATE TABLE tickets (
    ticket_id   text PRIMARY KEY,                      -- T-00031
    customer_id text NOT NULL REFERENCES customers,
    order_id    text REFERENCES orders ON DELETE CASCADE,
    opened_at   date NOT NULL,
    reason      text NOT NULL
);

-- The next order number: the checkout takes one per order (O-033365, O-033366 ...).
CREATE SEQUENCE order_number;

-- Indexes: only the primary keys above. They are what the checkout needs: write one order, find
-- one order by its id. The churn team asks another question, "every order of ONE customer", and
-- no index helps it: the database reads the whole orders table (33,364 rows) for each profile.
-- An index on customer_id would make that read short, and cost a little on every insert:
--     CREATE INDEX orders_by_customer ON orders (customer_id);
