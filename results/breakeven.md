# Night delivery breakeven analysis

Assumptions: 56 nights; store-night cost INR 2,300.00 per enabled store-night.

## 1. Night unit economics and break-even orders

SQL:
```sql
WITH order_cost AS (
 SELECT city_clean_final city,store_id,
  0.22*(gmv_num-discount_num)+delivery_fee_num-try_cast(c.rider_cost_per_order AS DOUBLE)-7.0 contribution
 FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
 WHERE o.since_launch AND o.is_night),
enabled AS (SELECT city,count(*) FILTER(WHERE lower(trim(night_enabled))='true') enabled_stores
 FROM raw_stores GROUP BY city),
city_orders AS (SELECT city,count(*) night_orders,sum(contribution) contribution FROM order_cost GROUP BY city),
city AS (SELECT e.city,e.enabled_stores,coalesce(o.night_orders,0) night_orders,coalesce(o.contribution,0) contribution,
 coalesce(o.contribution,0)/nullif(o.night_orders,0) contribution_per_order
 FROM enabled e LEFT JOIN city_orders o USING(city)),
allup AS (SELECT sum(night_orders) night_orders,sum(contribution) contribution,
 sum(enabled_stores) enabled_stores,sum(contribution)/nullif(sum(night_orders),0) contribution_per_order FROM city)
SELECT 'overall' scope,night_orders,enabled_stores,night_orders::DOUBLE/(enabled_stores*56) orders_per_store_night,
 contribution_per_order,2300.0/contribution_per_order break_even_orders_per_store_night,
 night_orders::DOUBLE/(enabled_stores*56)-2300.0/contribution_per_order gap_to_break_even
FROM allup
UNION ALL
SELECT city,night_orders,enabled_stores,night_orders::DOUBLE/(enabled_stores*56),contribution_per_order,
 2300.0/contribution_per_order,night_orders::DOUBLE/(enabled_stores*56)-2300.0/contribution_per_order FROM city
ORDER BY scope
```

Result:
| scope | night_orders | enabled_stores | orders_per_store_night | contribution_per_order | break_even_orders_per_store_night | gap_to_break_even |
| --- | --- | --- | --- | --- | --- | --- |
| Bengaluru | 10070.0 | 4.0 | 44.955357142857146 | 49.39267896722948 | 46.565605431646645 | -1.6102482887894993 |
| Gurugram | 5239.0 | 4.0 | 23.388392857142858 | 47.68468184768081 | 48.233518834138195 | -24.845125976995337 |
| Hyderabad | 5061.0 | 4.0 | 22.59375 | 49.65497443193047 | 46.31962912704658 | -23.725879127046582 |
| Mumbai | 8973.0 | 4.0 | 40.058035714285715 | 48.00829370333231 | 47.908388792421384 | -7.850353078135669 |
| overall | 29343.0 | 16.0 | 32.74888392857143 | 48.709626500357885 | 47.21859240663858 | -14.469708478067147 |

## 2. Enabled store ranking

SQL:
```sql
WITH x AS (SELECT o.store_id,s.city,count(*) night_orders,
 sum(0.22*(o.gmv_num-o.discount_num)+o.delivery_fee_num-try_cast(c.rider_cost_per_order AS DOUBLE)-7.0) contribution
 FROM orders_clean o JOIN raw_stores s USING(store_id)
 JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
 WHERE o.since_launch AND o.is_night AND lower(trim(s.night_enabled))='true'
 GROUP BY 1,2)
SELECT store_id,city,night_orders,night_orders::DOUBLE/56 orders_per_store_night,
 contribution-56*2300 margin_after_own_store_cost
FROM x ORDER BY margin_after_own_store_cost DESC
```

Result:
| store_id | city | night_orders | orders_per_store_night | margin_after_own_store_cost |
| --- | --- | --- | --- | --- |
| SBEN01 | Bengaluru | 2588 | 46.214285714285715 | 636.6163999999553 |
| SBEN03 | Bengaluru | 2471 | 44.125 | -5644.120399999898 |
| SBEN00 | Bengaluru | 2517 | 44.94642857142857 | -5952.618800000055 |
| SBEN02 | Bengaluru | 2494 | 44.535714285714285 | -6855.5999999999185 |
| SMUM02 | Mumbai | 2311 | 41.267857142857146 | -14538.24640000012 |
| SMUM00 | Mumbai | 2169 | 38.732142857142854 | -21832.701 |
| SMUM01 | Mumbai | 2248 | 40.142857142857146 | -21989.735199999996 |
| SMUM03 | Mumbai | 2245 | 40.089285714285715 | -26060.898000000016 |
| SHYD03 | Hyderabad | 1298 | 23.178571428571427 | -62991.95179999998 |
| SGUR02 | Gurugram | 1308 | 23.357142857142858 | -64234.84340000001 |
| SHYD01 | Hyderabad | 1263 | 22.553571428571427 | -66070.15459999998 |
| SGUR03 | Gurugram | 1322 | 23.607142857142858 | -66291.66080000003 |
| SHYD02 | Hyderabad | 1240 | 22.142857142857142 | -67020.57560000001 |
| SGUR00 | Gurugram | 1269 | 22.660714285714285 | -67416.63039999997 |
| SGUR01 | Gurugram | 1340 | 23.928571428571427 | -67436.81719999999 |
| SHYD00 | Hyderabad | 1260 | 22.5 | -67813.4924 |

## 3. Scenario what-ifs

SQL:
```sql
WITH enabled_by_city AS (
 SELECT city,count(*) FILTER(WHERE lower(trim(night_enabled))='true') enabled_stores
 FROM raw_stores GROUP BY city),
 orders_by_store AS (
 SELECT store_id,count(*) night_orders,
  sum(0.22*(gmv_num-discount_num)+delivery_fee_num-try_cast(c.rider_cost_per_order AS DOUBLE)-7.0) variable_margin
 FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
 WHERE o.since_launch AND o.is_night GROUP BY store_id),
 store_inputs AS (
 SELECT s.city,s.store_id,coalesce(s.enabled_stores,0) enabled_stores,
  coalesce(o.night_orders,0) night_orders,coalesce(o.variable_margin,0) variable_margin
 FROM (SELECT r.city,r.store_id,CASE WHEN lower(trim(r.night_enabled))='true' THEN 1 ELSE 0 END enabled_stores FROM raw_stores r) s
 LEFT JOIN orders_by_store o USING(store_id)),
 city_inputs AS (
 SELECT city,sum(enabled_stores) enabled_stores,sum(night_orders) night_orders,sum(variable_margin) variable_margin
 FROM store_inputs GROUP BY city),
 total_inputs AS (
 SELECT sum(enabled_stores) enabled_stores,sum(night_orders) night_orders,sum(variable_margin) night_variable_margin
 FROM city_inputs),
 selected_store AS (
 SELECT city,store_id,night_orders,variable_margin,
  row_number() OVER(PARTITION BY city ORDER BY night_orders DESC,store_id) rn FROM store_inputs WHERE enabled_stores=1),
 kept AS (SELECT city,sum(variable_margin) kept_variable_margin FROM selected_store WHERE rn<=2 GROUP BY city),
 group_user AS (
 SELECT a.customer_id,a.experiment_group,coalesce(u.variable_margin,0) variable_margin
 FROM raw_experiment_assignment a LEFT JOIN (
   SELECT o.customer_id,sum(0.22*(o.gmv_num-o.discount_num)+o.delivery_fee_num-
     try_cast(c.rider_cost_per_order AS DOUBLE)-7.0) variable_margin
   FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
   WHERE o.since_launch AND o.is_night GROUP BY o.customer_id) u USING(customer_id)),
 group_margin AS (SELECT experiment_group,count(*) users,avg(variable_margin) margin_per_user FROM group_user GROUP BY 1),
 hg AS (SELECT sum(enabled_stores)*56*2300 saved_store_cost,sum(variable_margin) contribution_lost
        FROM city_inputs WHERE city IN ('Hyderabad','Gurugram')),
 optimistic AS (SELECT sum(kept_variable_margin) kept_var FROM kept),
 conservative AS (SELECT sum(kept_variable_margin) kept_var FROM kept)
SELECT 'status quo' scenario,night_variable_margin,2300.0*enabled_stores*56 store_cost,
 night_variable_margin-2300.0*enabled_stores*56 net_margin,0.0 change_vs_status_quo,
 'Observed night volume and margin; all enabled stores open.' assumption FROM total_inputs
UNION ALL
SELECT 'switch off Hyderabad and Gurugram',night_variable_margin-contribution_lost,
 2300.0*(enabled_stores*56-saved_store_cost/2300.0),
 night_variable_margin-contribution_lost-(2300.0*(enabled_stores*56-saved_store_cost/2300.0)),
 saved_store_cost-contribution_lost,
 'No orders move elsewhere; lost city contribution is removed and those store-night costs are saved.'
FROM total_inputs CROSS JOIN hg
UNION ALL
SELECT 'keep two busiest stores per city (optimistic)',night_variable_margin,
 2300.0*(SELECT count(*) FROM city_inputs)*2*56,
 night_variable_margin-2300.0*(SELECT count(*) FROM city_inputs)*2*56,
 night_variable_margin-2300.0*(SELECT count(*) FROM city_inputs)*2*56-(night_variable_margin-2300.0*enabled_stores*56),
 'All city orders and variable margin move to the two kept stores; capacity and delivery time are not modelled.'
FROM total_inputs
UNION ALL
SELECT 'keep two busiest stores per city (conservative)',kept_var,
 2300.0*(SELECT count(*) FROM city_inputs)*2*56,kept_var-2300.0*(SELECT count(*) FROM city_inputs)*2*56,
 kept_var-2300.0*(SELECT count(*) FROM city_inputs)*2*56-(night_variable_margin-2300.0*enabled_stores*56),
 'Orders at closed stores are lost; only variable margin from the two kept stores in each city remains.'
FROM total_inputs CROSS JOIN conservative
UNION ALL
SELECT 'switch night off everywhere',0.0,0.0,0.0,
 -(night_variable_margin-2300.0*enabled_stores*56),
 'All night orders and variable contribution cease, and all fixed store cost is avoided.' FROM total_inputs
UNION ALL
SELECT 'all users on control pricing (extrapolated)',margin_per_user*(SELECT count(*) FROM raw_experiment_assignment),
 2300.0*(SELECT enabled_stores FROM total_inputs)*56,
 margin_per_user*(SELECT count(*) FROM raw_experiment_assignment)-2300.0*(SELECT enabled_stores FROM total_inputs)*56,
 margin_per_user*(SELECT count(*) FROM raw_experiment_assignment)-2300.0*(SELECT enabled_stores FROM total_inputs)*56-(SELECT night_variable_margin-2300.0*enabled_stores*56 FROM total_inputs),
 'Extrapolation: scale control margin per user to all assigned users. Status quo is a mixed population; compare the two pricing rows with each other.'
FROM group_margin WHERE experiment_group='control'
UNION ALL
SELECT 'all users on free_delivery pricing (extrapolated)',margin_per_user*(SELECT count(*) FROM raw_experiment_assignment),
 2300.0*(SELECT enabled_stores FROM total_inputs)*56,
 margin_per_user*(SELECT count(*) FROM raw_experiment_assignment)-2300.0*(SELECT enabled_stores FROM total_inputs)*56,
 margin_per_user*(SELECT count(*) FROM raw_experiment_assignment)-2300.0*(SELECT enabled_stores FROM total_inputs)*56-(SELECT night_variable_margin-2300.0*enabled_stores*56 FROM total_inputs),
 'Extrapolation: scale free_delivery margin per user to all assigned users. Status quo is a mixed population; compare the two pricing rows with each other.'
FROM group_margin WHERE experiment_group='free_delivery'
ORDER BY CASE scenario WHEN 'status quo' THEN 1 WHEN 'switch off Hyderabad and Gurugram' THEN 2 WHEN 'keep two busiest stores per city (optimistic)' THEN 3 WHEN 'keep two busiest stores per city (conservative)' THEN 4 WHEN 'switch night off everywhere' THEN 5 WHEN 'all users on control pricing (extrapolated)' THEN 6 ELSE 7 END
```

Result:
| scenario | night_variable_margin | store_cost | net_margin | change_vs_status_quo | assumption |
| --- | --- | --- | --- | --- | --- |
| status quo | 1429286.5704 | 2060800.0 | -631513.4295999999 | 0.0 | Observed night volume and margin; all enabled stores open. |
| switch off Hyderabad and Gurugram | 928162.6966 | 1030400.0 | -102237.30339999998 | 529276.1261999999 | No orders move elsewhere; lost city contribution is removed and those store-night costs are saved. |
| keep two busiest stores per city (optimistic) | 1429286.5704 | 1030400.0 | 398886.5704000001 | 1030400.0 | All city orders and variable margin move to the two kept stores; capacity and delivery time are not modelled. |
| keep two busiest stores per city (conservative) | 725765.4315999998 | 1030400.0 | -304634.5684000002 | 326878.8611999997 | Orders at closed stores are lost; only variable margin from the two kept stores in each city remains. |
| switch night off everywhere | 0.0 | 0.0 | 0.0 | 631513.4295999999 | All night orders and variable contribution cease, and all fixed store cost is avoided. |
| all users on control pricing (extrapolated) | 1692534.4746148693 | 2060800.0 | -368265.52538513066 | 263247.90421486925 | Extrapolation: scale control margin per user to all assigned users. Status quo is a mixed population; compare the two pricing rows with each other. |
| all users on free_delivery pricing (extrapolated) | 1168484.2339747846 | 2060800.0 | -892315.7660252154 | -260802.33642521547 | Extrapolation: scale free_delivery margin per user to all assigned users. Status quo is a mixed population; compare the two pricing rows with each other. |

### Scenario assertions

| Check | Actual | Expected | Tolerance | Status |
|---|---:|---:|---:|---|
| Status quo: net margin | -631513.43 | -631513.00 | 1.00 | PASS |
| Hyderabad/Gurugram off: store cost | 1030400.00 | 1030400.00 | 1.00 | PASS |
| Hyderabad/Gurugram off: net margin | -102237.30 | -102237.00 | 1.00 | PASS |
| Hyderabad/Gurugram off: change | 529276.13 | 529276.00 | 1.00 | PASS |
| Keep two optimistic: net margin | 398886.57 | 398887.00 | 1.00 | PASS |
| Keep two optimistic: change | 1030400.00 | 1030400.00 | 1.00 | PASS |
| Keep two conservative: net margin | -304634.57 | -304635.00 | 1.00 | PASS |
| Keep two conservative: change | 326878.86 | 326879.00 | 1.00 | PASS |
| Switch off everywhere: change | 631513.43 | 631513.00 | 1.00 | PASS |
| Control extrapolation: net margin | -368265.53 | -368266.00 | 1.00 | PASS |
| Free delivery extrapolation: net margin | -892315.77 | -892316.00 | 1.00 | PASS |
## 4. Sensitivity: extra orders needed for break-even

SQL:
```sql
WITH economics AS (SELECT count(*) orders,
 sum(0.22*(gmv_num-discount_num)+delivery_fee_num-try_cast(c.rider_cost_per_order AS DOUBLE)-7.0) variable_margin
 FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
 WHERE o.since_launch AND o.is_night),
stores AS (SELECT count(*) FILTER(WHERE lower(trim(night_enabled))='true') enabled FROM raw_stores)
SELECT orders,variable_margin/orders contribution_per_order,
 (2300.0*enabled*56-variable_margin)/(enabled*56*contribution_per_order) extra_orders_per_store_night,
 ((2300.0*enabled*56-variable_margin)/(enabled*56*contribution_per_order))/(orders/(enabled*56))*100 percent_increase_vs_current
FROM economics CROSS JOIN stores
```

Result:
| orders | contribution_per_order | extra_orders_per_store_night | percent_increase_vs_current |
| --- | --- | --- | --- |
| 29343 | 48.70962650035778 | 14.469708478067252 | 44.18382168267818 |

