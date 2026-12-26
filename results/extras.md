# Additional analysis

## On-time context and promise mix

SQL:
```sql
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END period,count(*) orders,
 avg(delivered_minutes_num) avg_delivered_minutes,
 count(*) FILTER(WHERE delivered_minutes_num<=10)::DOUBLE/count(*)*100 within_10_pct,
 count(*) FILTER(WHERE delivered_minutes_num<=15)::DOUBLE/count(*)*100 within_15_pct,
 count(*) FILTER(WHERE promised_minutes_num=10) promised_10,
 count(*) FILTER(WHERE promised_minutes_num=15) promised_15
FROM orders_clean WHERE since_launch GROUP BY 1 ORDER BY 1
```

Result:
| period | orders | avg_delivered_minutes | within_10_pct | within_15_pct | promised_10 | promised_15 |
| --- | --- | --- | --- | --- | --- | --- |
| day | 144383 | 9.121946489545168 | 66.58401612378188 | 96.78771046452837 | 144383 | 0 |
| night | 29343 | 12.51439866407661 | 28.35088436765157 | 80.31216985311659 | 0 | 29343 |

Night orders have 15-minute promises; day orders have 10-minute promises according to the measured promised-minute distribution. Rates at both thresholds are shown so the promise mix is visible.

## Night promo counts, shares and discount per order

SQL:
```sql
WITH base AS (SELECT CASE
 WHEN upper(trim(coalesce(promo_code,'')))='NIGHT15' THEN 'NIGHT15'
 WHEN upper(trim(coalesce(promo_code,'')))='SAVE15' THEN 'SAVE15'
 WHEN promo_code IS NULL OR trim(promo_code)='' THEN 'no promo' ELSE 'other promo' END promo,
 count(*) orders,sum(discount_num) discount_total,avg(discount_num) discount_per_order
 FROM orders_clean WHERE since_launch AND is_night GROUP BY 1)
SELECT promo,orders,orders::DOUBLE/sum(orders) OVER()*100 share_pct,discount_total,discount_per_order
FROM base ORDER BY promo
```

Result:
| promo | orders | share_pct | discount_total | discount_per_order |
| --- | --- | --- | --- | --- |
| NIGHT15 | 5317 | 18.120164945642912 | 318078.9399999999 | 59.82300921572313 |
| no promo | 24026 | 81.87983505435709 | 0.0 | 0.0 |

## NIGHT15 usage on day orders

SQL:
```sql
SELECT count(*) day_orders_using_night15 FROM orders_clean
WHERE since_launch AND NOT is_night AND upper(trim(coalesce(promo_code,'')))='NIGHT15'
```

Result:
| day_orders_using_night15 |
| --- |
| 0 |

## Night promo split by experiment group

SQL:
```sql
SELECT experiment_group,
 CASE WHEN upper(trim(coalesce(promo_code,'')))='NIGHT15' THEN 'NIGHT15'
      WHEN upper(trim(coalesce(promo_code,'')))='SAVE15' THEN 'SAVE15'
      WHEN promo_code IS NULL OR trim(promo_code)='' THEN 'no promo' ELSE 'other promo' END promo,
 count(*) orders,avg(discount_num) discount_per_order
FROM orders_clean o LEFT JOIN raw_experiment_assignment a USING(customer_id)
WHERE since_launch AND is_night GROUP BY 1,2 ORDER BY 1,2
```

Result:
| experiment_group | promo | orders | discount_per_order |
| --- | --- | --- | --- |
| control | NIGHT15 | 2480 | 60.127274193548416 |
| control | no promo | 11109 | 0.0 |
| free_delivery | NIGHT15 | 2837 | 59.55703207613672 |
| free_delivery | no promo | 12917 | 0.0 |

## Night margin per order if NIGHT15 discount were zero (what-if)

SQL:
```sql
WITH costs AS (SELECT count(*) FILTER(WHERE lower(trim(night_enabled))='true') enabled
 FROM raw_stores), bounds AS (SELECT date_diff('day',DATE '2026-09-28',max(CAST(created_ist_clean AS DATE)))+1 nights FROM orders_clean WHERE since_launch),
night AS (SELECT count(*) orders,sum(gmv_num) gmv,sum(discount_num) discount,sum(delivery_fee_num) fees,
 sum(try_cast(c.rider_cost_per_order AS DOUBLE)) rider FROM orders_clean o JOIN raw_cost_rider_by_hour c
 ON try_cast(c.hour AS INTEGER)=o.hour_clean WHERE since_launch AND is_night),
night15 AS (SELECT sum(discount_num) discount_removed FROM orders_clean
 WHERE since_launch AND is_night AND upper(trim(coalesce(promo_code,'')))='NIGHT15')
SELECT n.orders,n.gmv,n.discount,n.fees,n.rider,7.0*n.orders packaging,
 2300.0*costs.enabled*bounds.nights store_cost,
 (0.22*(n.gmv-n.discount)+n.fees-n.rider-7.0*n.orders-2300.0*costs.enabled*bounds.nights)/n.orders headline_margin_per_order,
 (0.22*(n.gmv-n.discount+coalesce(p.discount_removed,0))+n.fees-n.rider-7.0*n.orders-2300.0*costs.enabled*bounds.nights)/n.orders night15_discount_zero_whatif_margin_per_order
FROM night n CROSS JOIN costs CROSS JOIN bounds CROSS JOIN night15 p
```

Result:
| orders | gmv | discount | fees | rider | packaging | store_cost | headline_margin_per_order | night15_discount_zero_whatif_margin_per_order |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 29343 | 13940154.260000026 | 318078.9399999999 | 339725.0 | 1701894.0 | 205401.0 | 2060800.0 | -21.521774515216382 | -19.13696836724242 |

## Cancelled and delivered counts/rates by period

SQL:
```sql
SELECT CASE WHEN extract(hour FROM created_ist)<4 THEN 'night' ELSE 'day' END period,
 count(*) FILTER(WHERE status='CANCELLED') cancelled,
 count(*) FILTER(WHERE status='DELIVERED') delivered,
 count(*) FILTER(WHERE status='CANCELLED')::DOUBLE/count(*) cancellation_rate
FROM orders_dedup_not_test WHERE created_ist>=TIMESTAMP '2026-09-28 00:00:00'
 AND status IN ('CANCELLED','DELIVERED') GROUP BY 1 ORDER BY 1
```

Result:
| period | cancelled | delivered | cancellation_rate |
| --- | --- | --- | --- |
| day | 3684 | 144383 | 0.02488062836418648 |
| night | 1253 | 29343 | 0.0409530657602301 |

## Night cancellations by experiment group

SQL:
```sql
WITH p AS (SELECT a.experiment_group,
 CASE WHEN extract(hour FROM o.created_ist)<4 THEN 'night' ELSE 'day' END period,o.status
 FROM orders_dedup_not_test o JOIN raw_experiment_assignment a USING(customer_id)
 WHERE o.created_ist>=TIMESTAMP '2026-09-28 00:00:00' AND o.status IN ('CANCELLED','DELIVERED'))
SELECT experiment_group,count(*) FILTER(WHERE status='CANCELLED') cancelled,
 count(*) FILTER(WHERE status='DELIVERED') delivered,
 count(*) FILTER(WHERE status='CANCELLED')::DOUBLE/count(*) cancellation_rate
FROM p WHERE period='night' GROUP BY 1 ORDER BY 1
```

Result:
| experiment_group | cancelled | delivered | cancellation_rate |
| --- | --- | --- | --- |
| control | 556 | 13589 | 0.03930717568045246 |
| free_delivery | 697 | 15754 | 0.0423682450914838 |

## Promised-minute distribution population consistency

SQL:
```sql
SELECT 'orders_typed delivered non-test raw' stage,count(*) rows FROM orders_typed
 WHERE status='DELIVERED' AND NOT coalesce(try_cast(is_test AS BOOLEAN),false) AND customer_id<>'C_TEST_QA'
UNION ALL SELECT 'orders_dedup_not_test delivered',count(*) FROM orders_dedup_not_test WHERE status='DELIVERED'
UNION ALL SELECT 'orders_clean delivered since launch',count(*) FROM orders_clean WHERE since_launch
UNION ALL SELECT 'all cleaned delivered',count(*) FROM orders_clean
```

Result:
| stage | rows |
| --- | --- |
| orders_typed delivered non-test raw | 320442 |
| orders_dedup_not_test delivered | 316981 |
| orders_clean delivered since launch | 173726 |
| all cleaned delivered | 316981 |

Explanation: the earlier promised-minute distribution used delivered non-test rows before deduplication and without the since-launch filter. `orders_clean` additionally removes duplicate rows and is since-launch only; the stage counts above show the exact bridge.

