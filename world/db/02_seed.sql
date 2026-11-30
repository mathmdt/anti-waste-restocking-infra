-- Fill the empty database from the world's JSON file (mounted read-only at /world/data).
-- Runs once, on the first start of an empty volume. About 2 seconds: 2,000 customers,
-- 33,364 orders and their deliveries, 1,112 tickets. pg_read_file reads a file on the
-- database's own machine (only the database owner may do it); jsonb turns the text into rows.

CREATE TEMP TABLE world AS
    SELECT pg_read_file('/world/data/customers.json')::jsonb AS j;

CREATE TEMP TABLE world_customers AS
    SELECT c FROM world, jsonb_array_elements(world.j -> 'customers') AS c;

INSERT INTO customers
SELECT c ->> 'id', c ->> 'first_name', c ->> 'last_name', c ->> 'district', (c ->> 'home_node')::int,
       c ->> 'store', (c ->> 'delivery_min')::double precision, (c ->> 'signup')::date
FROM world_customers;

-- each order is [order id, placed at, total EUR, items, promised minutes, delivered after minutes]
INSERT INTO orders (order_id, customer_id, placed_at, total_eur, items, placed_by)
SELECT o ->> 0, c ->> 'id', (o ->> 1)::timestamp, (o ->> 2)::numeric, (o ->> 3)::int, 'history'
FROM world_customers, jsonb_array_elements(c -> 'orders') AS o;

INSERT INTO deliveries (order_id, promised_min, delivered_min)
SELECT o ->> 0, (o ->> 4)::int, (o ->> 5)::int
FROM world_customers, jsonb_array_elements(c -> 'orders') AS o;

-- each ticket is [ticket id, order id, opened on, reason]
INSERT INTO tickets (ticket_id, customer_id, order_id, opened_at, reason)
SELECT t ->> 0, c ->> 'id', t ->> 1, (t ->> 2)::date, t ->> 3
FROM world_customers, jsonb_array_elements(c -> 'tickets') AS t;

SELECT setval('order_number', (SELECT max(substr(order_id, 3)::int) FROM orders));
ANALYZE;
