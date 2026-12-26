"""Recomputes report figures that are not in the 12 answers (run after 02_clean_and_answer.py)."""
import duckdb

con = duckdb.connect("clean.duckdb", read_only=True)

ORDER_MARGIN = """0.22*(o.gmv_num-o.discount_num)+o.delivery_fee_num
  -try_cast(c.rider_cost_per_order AS DOUBLE)-7.0"""

# M2: margin per order by hour band and city (night store cost: 4 stores x 56 nights x 2,300 per city)
BAND_CITY = f"""
WITH x AS (
  SELECT o.city_clean_final AS city,
         CASE WHEN o.hour_clean<4 THEN '00-04' WHEN o.hour_clean<10 THEN '04-10'
              WHEN o.hour_clean<16 THEN '10-16' WHEN o.hour_clean<22 THEN '16-22' ELSE '22-24' END AS band,
         count(*) AS orders, sum({ORDER_MARGIN}) AS variable_margin
  FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
  WHERE o.since_launch GROUP BY 1,2)
SELECT city, band, orders,
       (variable_margin - CASE WHEN band='00-04' THEN 4*56*2300 ELSE 0 END)/orders AS margin_per_order
FROM x ORDER BY city, band"""

# Scenario: every assigned user in a city behaves like that city's control group (25 rupee night fee)
FEE_SCENARIO = f"""
WITH n AS (
  SELECT o.customer_id, sum({ORDER_MARGIN}) AS m
  FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
  WHERE o.since_launch AND o.is_night GROUP BY 1),
u AS (
  SELECT trim(x.city) AS city, a.experiment_group, coalesce(n.m,0) AS m
  FROM raw_experiment_assignment a JOIN raw_customers x USING (customer_id) LEFT JOIN n USING (customer_id))
SELECT city, avg(m) FILTER (WHERE experiment_group='control')*count(*) - 4*56*2300 AS margin_with_fee
FROM u GROUP BY 1 ORDER BY 1"""

if __name__ == "__main__":
    band = con.execute(BAND_CITY).fetchall()
    fee = dict(con.execute(FEE_SCENARIO).fetchall())
    for row in band:
        print(row)
    print(fee)
    night = {city: m for city, b, _, m in band if b == "00-04"}
    for city, expected in {"Bengaluru": -1.77, "Mumbai": -9.41, "Gurugram": -50.65, "Hyderabad": -52.14}.items():
        assert abs(night[city] - expected) < 0.01
    assert round((fee["Bengaluru"] + fee["Mumbai"]) / 1e5, 2) == 0.69
    print("report checks passed")
