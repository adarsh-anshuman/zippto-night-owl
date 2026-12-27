-- Zippto Night Owl: cleaning (M1) and the 12 questions (M3). DuckDB.
-- Run from the repo root: python src/pipeline.py

CREATE OR REPLACE TABLE raw AS
SELECT * FROM read_csv('data/raw/orders.csv', header=true,
    types={'created_at':'VARCHAR', 'is_test':'BOOLEAN'});
CREATE OR REPLACE TABLE stores AS SELECT * FROM read_csv('data/raw/stores.csv', header=true);
CREATE OR REPLACE TABLE experiment AS SELECT * FROM read_csv('data/raw/experiment_assignment.csv', header=true);
CREATE OR REPLACE TABLE rider_cost AS SELECT * FROM read_csv('data/raw/cost_rider_by_hour.csv', header=true);

-- Fix 1 and 2: one spelling per city, and one clock (IST).
-- Timestamps ending in 'Z' are UTC (legacy_pos) and get +05:30. The rest are already IST.
CREATE OR REPLACE TABLE normalised AS
SELECT * EXCLUDE (city, created_at),
    CASE lower(trim(city))
        WHEN 'bengaluru' THEN 'Bengaluru' WHEN 'bangalore' THEN 'Bengaluru' WHEN 'blr' THEN 'Bengaluru'
        WHEN 'mumbai' THEN 'Mumbai' WHEN 'bombay' THEN 'Mumbai'
        WHEN 'gurugram' THEN 'Gurugram' WHEN 'gurgaon' THEN 'Gurugram'
        WHEN 'hyderabad' THEN 'Hyderabad' WHEN 'hyd' THEN 'Hyderabad'
    END AS city,
    CAST(replace(replace(created_at, 'Z', ''), 'T', ' ') AS TIMESTAMP)
        + CASE WHEN created_at LIKE '%Z' THEN INTERVAL 330 MINUTE ELSE INTERVAL 0 MINUTE END AS ts_ist
FROM raw;

-- Fix 3: duplicates share order_id and status.
CREATE OR REPLACE TABLE deduped AS
SELECT * FROM normalised
QUALIFY row_number() OVER (PARTITION BY order_id, status ORDER BY source_system) = 1;

-- Fix 4: drop test orders.
CREATE OR REPLACE TABLE no_test AS SELECT * FROM deduped WHERE NOT is_test;

-- Fix 5: refunds are negative rows with id '<order_id>-R'. Attach them to the original order.
CREATE OR REPLACE TABLE refunds AS
SELECT regexp_replace(order_id, '-R$', '') AS order_id, sum(-gmv) AS refund_gmv
FROM no_test WHERE status = 'REFUNDED' GROUP BY 1;

CREATE OR REPLACE TABLE orders AS
SELECT o.order_id, o.customer_id, o.store_id, o.city, o.ts_ist, o.gmv, o.discount, o.delivery_fee,
    coalesce(r.refund_gmv, 0) AS refund_gmv,
    o.gmv - coalesce(r.refund_gmv, 0) AS net_gmv,
    CAST(o.delivered_minutes <= o.promised_minutes AS INTEGER) AS on_time,
    hour(o.ts_ist) AS hour,
    hour(o.ts_ist) < 4 AS is_night,
    CASE WHEN hour(o.ts_ist) < 4 THEN '00-04 Night'
         WHEN hour(o.ts_ist) < 6 THEN '04-06 Early'
         WHEN hour(o.ts_ist) < 12 THEN '06-12 Morning'
         WHEN hour(o.ts_ist) < 18 THEN '12-18 Afternoon'
         WHEN hour(o.ts_ist) < 22 THEN '18-22 Evening'
         ELSE '22-24 Late Evening' END AS hour_band,
    o.ts_ist >= TIMESTAMP '2026-09-28 00:00:00' AS since_launch,
    date_diff('day', DATE '2026-08-03', CAST(o.ts_ist AS DATE)) // 7 + 1 AS week_num,
    e.experiment_group,
    -- net revenue follows cost_sheet.json: 22% of (GMV - discount) + delivery fee
    0.22 * (o.gmv - o.discount) + o.delivery_fee AS net_revenue,
    c.rider_cost_per_order AS rider_cost,
    7.0 AS packaging_cost
FROM no_test o
LEFT JOIN refunds r USING (order_id)
JOIN experiment e USING (customer_id)
JOIN rider_cost c ON c.hour = hour(o.ts_ist)
WHERE o.status = 'DELIVERED';

-- Night store cost: Rs 2,300 per night-enabled store per night since launch (56 nights),
-- including nights with no orders. It is spread over that store's night orders in the same week.
CREATE OR REPLACE TABLE store_week_cost AS
SELECT s.store_id, w.week_num, CAST(2300 * 7 AS DOUBLE) AS cost
FROM stores s CROSS JOIN (SELECT unnest(range(9, 17)) AS week_num) w
WHERE s.night_enabled;

CREATE OR REPLACE TABLE orders_costed AS
WITH night_counts AS (
    SELECT store_id, week_num, count(*) AS n FROM orders WHERE is_night AND since_launch GROUP BY 1, 2
)
SELECT o.*,
    CASE WHEN o.is_night AND o.since_launch THEN c.cost / n.n ELSE 0 END AS store_cost
FROM orders o
LEFT JOIN night_counts n USING (store_id, week_num)
LEFT JOIN store_week_cost c USING (store_id, week_num);

-- Q1
SELECT count(*) AS delivered_orders FROM orders;

-- Q2
SELECT city, round(sum(net_gmv), 2) AS net_gmv,
       rank() OVER (ORDER BY sum(net_gmv) DESC) AS city_rank
FROM orders WHERE since_launch GROUP BY city ORDER BY city_rank;

-- Q3
SELECT round(100.0 * avg(CAST(is_night AS INTEGER)), 2) AS night_share_pct FROM orders WHERE since_launch;

-- Q4
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period, round(avg(gmv), 2) AS aov
FROM orders WHERE since_launch GROUP BY 1 ORDER BY 1 DESC;

-- Q5
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period, round(100.0 * avg(on_time), 2) AS on_time_pct
FROM orders WHERE since_launch GROUP BY 1 ORDER BY 1 DESC;

-- Q6
WITH totals AS (
    SELECT is_night, count(*) AS n, sum(net_revenue - rider_cost - packaging_cost) AS cm_before_store
    FROM orders WHERE since_launch GROUP BY 1
)
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
    round((cm_before_store - CASE WHEN is_night THEN (SELECT sum(cost) FROM store_week_cost) ELSE 0 END) / n, 2) AS cm_per_order
FROM totals ORDER BY 1 DESC;

-- Q7
WITH night AS (
    SELECT city, count(*) AS n, sum(net_revenue - rider_cost - packaging_cost) AS cm
    FROM orders WHERE since_launch AND is_night GROUP BY 1
), store_cost AS (
    SELECT s.city, sum(c.cost) AS cost FROM store_week_cost c JOIN stores s USING (store_id) GROUP BY 1
)
SELECT city, round((cm - cost) / n, 2) AS night_cm_per_order
FROM night JOIN store_cost USING (city) ORDER BY night_cm_per_order;

-- Q8
WITH c AS (
    SELECT customer_id, count(*) AS n FROM orders WHERE since_launch AND is_night GROUP BY 1
)
SELECT round(100.0 * count(*) FILTER (WHERE n >= 2) / count(*), 2) AS night_repeat_pct FROM c;

-- Q9
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
       round(100.0 * sum(refund_gmv) / sum(gmv), 2) AS refund_rate_pct
FROM orders WHERE since_launch GROUP BY 1 ORDER BY 1 DESC;

-- Q10
SELECT (SELECT count(*) FROM normalised) - (SELECT count(*) FROM deduped) AS duplicate_rows_removed;

-- Q11
SELECT count(*) AS raw_utc_rows FROM raw WHERE created_at LIKE '%Z';

-- Q12
WITH users AS (
    SELECT experiment_group, count(*) AS assigned FROM experiment GROUP BY 1
), night AS (
    SELECT experiment_group, count(*) AS orders FROM orders WHERE since_launch AND is_night GROUP BY 1
), rate AS (
    SELECT experiment_group, orders * 1.0 / assigned AS per_user FROM users JOIN night USING (experiment_group)
)
SELECT round(f.per_user, 4) AS free_delivery, round(c.per_user, 4) AS control,
       round(100 * (f.per_user / c.per_user - 1), 2) AS lift_pct
FROM rate f, rate c WHERE f.experiment_group = 'free_delivery' AND c.experiment_group = 'control';
