-- Q1: Delivered orders after cleaning, all 16 weeks (02_clean_and_answer.py).
SELECT count(*) AS delivered_orders_after_cleaning
FROM orders_clean;

-- Q2: Net GMV by city since launch; refund GMV stays negative and is
-- attributed to the base order's city and date (02_clean_and_answer.py).
WITH r AS (
  SELECT city, sum(refund_gmv) AS refund_gmv
  FROM refund_by_base
  WHERE base_date >= DATE '2026-09-28'
  GROUP BY 1
),
g AS (
  SELECT city_clean_final AS city, sum(gmv_num) AS delivered_gmv
  FROM orders_clean
  WHERE since_launch
  GROUP BY 1
)
SELECT g.city, g.delivered_gmv + coalesce(r.refund_gmv, 0) AS net_gmv
FROM g LEFT JOIN r USING (city)
ORDER BY net_gmv DESC;

-- Q3: Night share of delivered orders since launch (02_clean_and_answer.py).
SELECT count(*) FILTER (WHERE is_night)::DOUBLE / count(*) * 100 AS night_order_share_pct
FROM orders_clean
WHERE since_launch;

-- Q4: Average GMV per delivered order, night versus day (02_clean_and_answer.py).
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
       avg(gmv_num) AS aov
FROM orders_clean
WHERE since_launch
GROUP BY 1
ORDER BY 1;

-- Q5: On-time percentage uses delivered_minutes_num <= promised_minutes_num (02_clean_and_answer.py).
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
       count(*) FILTER (WHERE delivered_minutes_num <= promised_minutes_num)::DOUBLE
         / count(*) * 100 AS on_time_pct
FROM orders_clean
WHERE since_launch
GROUP BY 1
ORDER BY 1;

-- Q6: Contribution margin per order, including all enabled-store night costs (02_clean_and_answer.py).
WITH night_count AS (
  SELECT count(DISTINCT CAST(created_ist_clean AS DATE)) AS n
  FROM orders_clean
  WHERE since_launch AND is_night
),
enabled AS (
  SELECT count(*) AS n
  FROM raw_stores
  WHERE lower(trim(night_enabled)) = 'true'
),
base AS (
  SELECT CASE WHEN o.is_night THEN 'night' ELSE 'day' END AS period,
         count(*) AS orders,
         sum(o.gmv_num) AS gmv,
         sum(o.discount_num) AS discount,
         sum(0.22 * (o.gmv_num - o.discount_num) + o.delivery_fee_num) AS net_revenue,
         sum(try_cast(c.rider_cost_per_order AS DOUBLE)) AS rider_cost,
         sum(7.0) AS packaging,
         CASE WHEN o.is_night
              THEN 2300.0 * (SELECT n FROM enabled) * (SELECT n FROM night_count)
              ELSE 0 END AS store_cost
  FROM orders_clean o
  JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER) = o.hour_clean
  WHERE o.since_launch
  GROUP BY 1, o.is_night
)
SELECT period, orders, gmv, discount, net_revenue, rider_cost, packaging, store_cost,
       net_revenue - rider_cost - packaging - store_cost AS margin,
       (net_revenue - rider_cost - packaging - store_cost) / orders AS margin_per_order
FROM base
ORDER BY period;

-- Q6 sensitivity: reverse 22% goods margin on refunded GMV, retaining fixed store cost.
WITH bounds AS (
  SELECT date_diff('day', DATE '2026-09-28', max(CAST(created_ist_clean AS DATE))) + 1 AS nights
  FROM orders_clean WHERE since_launch
),
enabled AS (
  SELECT count(*) AS n FROM raw_stores WHERE lower(trim(night_enabled)) = 'true'
),
rev AS (
  SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
         count(*) AS orders,
         sum(0.22 * (gmv_num - discount_num) + delivery_fee_num) AS net_revenue,
         sum(try_cast(c.rider_cost_per_order AS DOUBLE)) AS rider,
         sum(7.0) AS packaging,
         CASE WHEN is_night THEN 2300.0 * (SELECT n FROM enabled) * (SELECT nights FROM bounds)
              ELSE 0 END AS store_cost
  FROM orders_clean o
  JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER) = o.hour_clean
  WHERE since_launch
  GROUP BY 1, is_night
),
refunds AS (
  SELECT CASE WHEN base_hour < 4 THEN 'night' ELSE 'day' END AS period,
         sum(-gmv_num) * 0.22 AS reversal
  FROM refunds_clean
  WHERE CAST(base_created_ist AS DATE) >= DATE '2026-09-28'
  GROUP BY 1
)
SELECT rev.period,
       (net_revenue - rider - packaging - store_cost) / orders AS headline_margin_per_order,
       (net_revenue - rider - packaging - store_cost - coalesce(reversal, 0)) / orders
         AS refund_reversal_sensitivity_per_order
FROM rev LEFT JOIN refunds USING (period)
ORDER BY rev.period;

-- Q7: Ranked city contribution margin per night order, with each city's own store cost (02_clean_and_answer.py).
WITH nights AS (
  SELECT count(DISTINCT CAST(created_ist_clean AS DATE)) AS n
  FROM orders_clean WHERE since_launch AND is_night
),
stores AS (
  SELECT city, count(*) FILTER (WHERE lower(trim(night_enabled)) = 'true') AS enabled
  FROM raw_stores GROUP BY 1
),
city_margin AS (
  SELECT city_clean_final AS city,
         count(*) AS orders,
         sum(0.22 * (gmv_num - discount_num) + delivery_fee_num) AS revenue,
         sum(try_cast(c.rider_cost_per_order AS DOUBLE)) AS rider,
         sum(7.0) AS packaging
  FROM orders_clean o
  JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER) = o.hour_clean
  WHERE since_launch AND is_night
  GROUP BY 1
)
SELECT m.city, m.orders, m.revenue, m.rider, m.packaging,
       2300.0 * s.enabled * n.n AS store_cost,
       (m.revenue - m.rider - m.packaging - 2300.0 * s.enabled * n.n) / m.orders
         AS margin_per_night_order
FROM city_margin m
JOIN stores s USING (city)
CROSS JOIN nights n
ORDER BY margin_per_night_order;

-- Q8: Customers with two or more delivered night orders divided by night customers (02_clean_and_answer.py).
WITH per_customer AS (
  SELECT customer_id, count(*) AS night_orders
  FROM orders_clean
  WHERE since_launch AND is_night
  GROUP BY 1
)
SELECT count(*) AS customers_with_night_order,
       count(*) FILTER (WHERE night_orders >= 2) AS repeat_customers,
       count(*) FILTER (WHERE night_orders >= 2)::DOUBLE / count(*) * 100 AS repeat_rate_pct
FROM per_customer;

-- Q9: Refunded GMV / delivered GMV by base-order night/day period (02_clean_and_answer.py).
WITH refunds AS (
  SELECT CASE WHEN base_hour < 4 THEN 'night' ELSE 'day' END AS period,
         sum(refund_gmv) AS refund_gmv
  FROM refund_by_base
  WHERE base_date >= DATE '2026-09-28'
  GROUP BY 1
),
gross AS (
  SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period,
         sum(gmv_num) AS gmv
  FROM orders_clean
  WHERE since_launch
  GROUP BY 1
)
SELECT g.period,
       abs(coalesce(r.refund_gmv, 0)) / g.gmv * 100 AS refunded_gmv_pct
FROM gross g LEFT JOIN refunds r USING (period)
ORDER BY 1;

-- Q10: Extra rows removed by deduping order_id (02_clean_and_answer.py).
SELECT count(*) - count(DISTINCT order_id) AS duplicate_order_rows_removed
FROM orders_city;

-- Q11: Raw timestamps explicitly stamped Z or +00:00 (02_clean_and_answer.py).
SELECT count(*) AS raw_utc_stamped_rows
FROM raw_orders
WHERE regexp_matches(created_at, '[zZ]$|[+]00:00$');

-- Q12: Mean night orders per assigned user, including zero-order users, and free-delivery lift.
-- Mirrors 06_experiment_main.py's assigned-user left join and since-launch delivered night count.
WITH orders AS (
  SELECT o.customer_id,
         count(*) FILTER (WHERE o.is_night) AS night_orders
  FROM orders_clean o
  WHERE o.since_launch
  GROUP BY 1
),
users AS (
  SELECT a.customer_id, a.experiment_group, coalesce(o.night_orders, 0) AS night_orders
  FROM raw_experiment_assignment a
  LEFT JOIN orders o USING (customer_id)
),
group_means AS (
  SELECT experiment_group, avg(night_orders) AS night_orders_per_assigned_user
  FROM users
  GROUP BY 1
)
SELECT max(night_orders_per_assigned_user) FILTER (WHERE experiment_group = 'free_delivery')
         AS free_delivery_night_orders_per_user,
       max(night_orders_per_assigned_user) FILTER (WHERE experiment_group = 'control')
         AS control_night_orders_per_user,
       (max(night_orders_per_assigned_user) FILTER (WHERE experiment_group = 'free_delivery')
        / max(night_orders_per_assigned_user) FILTER (WHERE experiment_group = 'control') - 1) * 100
         AS lift_pct
FROM group_means;
