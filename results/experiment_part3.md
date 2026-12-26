# Experiment Part 3

Assigned users: 42,000, with zero-order users included.

## 1. Night AOV and discount

Code / query:
```python
SELECT customer_id,gmv_num,discount_num FROM orders_clean WHERE since_launch AND is_night
orders = orders_clean.query("since_launch and is_night").merge(assignment); bootstrap users with replacement within group, retaining each sampled user's orders; compare order-level AOV. Welch t-test treats orders as independent.
```

Result:
free AOV=475.5359; control AOV=474.5427; difference=0.9932; customer-bootstrap 95% CI [-4.0508,6.0886], bootstrap p=0.7065; Welch t=0.37565, p=0.70718091. Order-level mean night discount/order: free=10.7251; control=10.9733.

## 2. Assigned group sizes by city and city x group chi-square

Code / query:
```python
city x group counts = crosstab(assigned users by customer city and experiment group); scipy.stats.chi2_contingency(table)
```

Result:

experiment_group  control  free_delivery
city                                    
Bengaluru            7119           7255
Gurugram             3798           3729
Hyderabad            3731           3727
Mumbai               6254           6387
chi-square=2.406157, df=3, p=0.49248948

## Average signup date and share signed up before 2026-06-01

Code / query:
```python
pandas groupby mean(signup_date); mean(signup_date < 2026-06-01)
```

Result:

                  users                mean_signup
experiment_group                                  
control           20902 2026-01-14 10:20:55.918094
free_delivery     21098 2026-01-17 09:11:16.727652
share before cutoff:
experiment_group
control          0.839680
free_delivery    0.836383

## Pre-launch orders per user by city x group

Code / query:
```python
SQL: per-user pre-launch order counts, then average by city and group
```

Result:
     city experiment_group  pre_orders_per_user  ordering_users  assigned_users
Bengaluru          control             3.358056            6051            7119
Bengaluru    free_delivery             3.374225            6307            7255
 Gurugram          control             3.422591            3267            3798
 Gurugram    free_delivery             3.422902            3233            3729
Hyderabad          control             3.445725            3226            3731
Hyderabad    free_delivery             3.366246            3219            3727
   Mumbai          control             3.453949            5383            6254
   Mumbai    free_delivery             3.460623            5558            6387

## Pre-launch share ordered by group x city, Holm p-values

Code / query:
```python
WITH p AS (SELECT a.customer_id,a.experiment_group,c.city,count(o.order_id) n
 FROM raw_experiment_assignment a LEFT JOIN raw_customers c USING(customer_id)
 LEFT JOIN orders_dedup_not_test o ON o.customer_id=a.customer_id AND o.status='DELIVERED'
 AND o.created_ist>=TIMESTAMP '2026-08-03' AND o.created_ist<TIMESTAMP '2026-09-28' GROUP BY 1,2,3)
 SELECT city,experiment_group,count(*) users,count(*) FILTER(WHERE n>0) ordered_users FROM p GROUP BY 1,2 ORDER BY 1,2
```

Result:
     city  free_share  control_share  difference    ci_low  ci_high        p   holm_p
Bengaluru    0.869331       0.849979    0.019353  0.007997 0.030709 0.000836 0.003343
 Gurugram    0.866988       0.860190    0.006799 -0.008707 0.022305 0.390245 0.780489
Hyderabad    0.863697       0.864648   -0.000950 -0.016502 0.014601 0.904675 0.904675
   Mumbai    0.870205       0.860729    0.009476 -0.002422 0.021374 0.118451 0.355353

## Overall pre-launch ordered-share test stratified by city

Code / query:
```python
WITH p AS (SELECT a.customer_id,a.experiment_group,c.city,count(o.order_id) n
 FROM raw_experiment_assignment a LEFT JOIN raw_customers c USING(customer_id)
 LEFT JOIN orders_dedup_not_test o ON o.customer_id=a.customer_id AND o.status='DELIVERED'
 AND o.created_ist>=TIMESTAMP '2026-08-03' AND o.created_ist<TIMESTAMP '2026-09-28' GROUP BY 1,2,3)
 SELECT city,experiment_group,count(*) users,count(*) FILTER(WHERE n>0) ordered_users FROM p GROUP BY 1,2 ORDER BY 1,2
```

Result:
Cochran-Mantel-Haenszel test: chi-square=9.833376, df=1, p=0.0017137351. The difference is statistically detectable after city stratification, though not proof assignment failed.

## Pre-launch orders/user, AOV, early-hour share and ordered share

Code / query:
```python
SQL: user-level pre-period metrics; aggregate by assigned group
```

Result:
orders/user:
experiment_group
control          3.414123
free_delivery    3.407574
pre-launch AOV:
experiment_group
control          496.155123
free_delivery    499.783715
share ordered (%):
experiment_group
control          85.766912
free_delivery    86.818656
share of pre-launch orders placed 00:00-04:59 (%):
experiment_group
control          0.0
free_delivery    0.0

## Pre-launch order-level AOV test

Code / query:
```python
Welch t-test on delivered pre-launch order GMV, grouped by assigned users
```

Result:
free=575.7114; control=577.8675; difference=-2.1560; t=-1.483035; p=0.13806724.

Pre-launch ordered-share difference: city-stratified CMH p=0.0017137; it is statistically detectable after city stratification, though not proof assignment failed. A significant p-value flags measured imbalance but is not proof that randomisation failed.
## 3. Adjusted post-launch night orders effect

Code / query:
```python
numpy OLS with pre_ordered, pre_orders, pre-AOV and city indicators; HC1 robust covariance
```

Result:
SELECT/OLS code: design columns intercept, treatment, pre_ordered, pre_orders, pre_aov, city dummies; HC1 sandwich covariance. Treatment estimate=0.09671752, SE=0.01512303, 95% CI [0.06707606,0.12635897], p=1.6183019e-10. Raw comparison=0.09658; earlier CUPED=0.09660; adjusted minus raw=0.00013752.

## Adjusted-effect subgroup: pre_ordered=0

Code / query:
```python
Within subgroup, free minus control night orders/user; delta-method CI
```

Result:
free=0.78317152; control=0.60201681; difference=0.18115471; 95% CI [0.10040913,0.26190030], p=1.0960162e-05; users=5,756.

## Adjusted-effect subgroup: pre_ordered=1

Code / query:
```python
Within subgroup, free minus control night orders/user; delta-method CI
```

Result:
free=0.74116941; control=0.65811346; difference=0.08305595; 95% CI [0.05120448,0.11490742], p=3.2062899e-07; users=36,244.

## 4. Total delivered orders per assigned user

Code / query:
```python
post CTE filters night and day separately; group differences use delta-method CI
```

Result:
free total=4.20063513; control total=4.07142857; total difference=0.12920656, 95% CI [0.06352907,0.19488405], p=0.00011531166.
Day-only difference free-control=0.03262989, 95% CI [-0.02597693,0.09123670], p=0.27516377.
Night-only difference free-control=0.09657667, 95% CI [0.06696033,0.12619301], p=1.6435899e-10. Day plus night differences equal total difference: 0.12920656.

## 5. Weekly panel clustered regression

Code / query:
```python
WITH weeks AS (SELECT unnest(generate_series(1,8))::INTEGER week_no),
counts AS (SELECT customer_id,
 CAST(floor(date_diff('day',DATE '2026-09-28',CAST(created_ist_clean AS DATE))/7.0)+1 AS INTEGER) week_no,
 count(*) FILTER(WHERE is_night) night_orders,count(*) FILTER(WHERE NOT is_night) day_orders
 FROM orders_clean WHERE since_launch AND created_ist_clean<TIMESTAMP '2026-11-23 00:00:00' GROUP BY 1,2)
SELECT a.customer_id,a.experiment_group,w.week_no,coalesce(c.night_orders,0) night_orders,
 coalesce(c.day_orders,0) day_orders FROM raw_experiment_assignment a CROSS JOIN weeks w
 LEFT JOIN counts c ON c.customer_id=a.customer_id AND c.week_no=w.week_no
```

Result:
panel rows=336,000; treatment-by-week slope=-0.00337466, customer-clustered SE=0.00044860, 95% CI [-0.00425392,-0.00249540], p=5.3704345e-14. Model includes treatment, treatment x week, and week fixed effects.

## Weeks 1-2 vs weeks 7-8 lift fade

Code / query:
```python
Per-user early=(weeks 1 and 2 mean), late=(weeks 7 and 8 mean); bootstrap users within group
```

Result:
difference-in-changes free-control=-0.02219494 orders/user/week; bootstrap 95% CI [-0.02775831,-0.01632054]. Negative means relative lift fades.

## 6. Night cancellation rate by group

Code / query:
```python
SQL: deduped non-test cancellation and delivery counts by assigned group; two-proportion z-test
```

Result:
counts:
experiment_group  cancelled  delivered
         control        556      13589
   free_delivery        697      15754
free-control rate difference=0.306107%, 95% CI [-0.138081%,0.750295%], z=1.347024, p=0.1779725.

## Night on-time and average delivery minutes

Code / query:
```python
Order-level aggregates on delivered since-launch night orders: avg delivered minutes and on-time share by group
```

Result:
experiment_group  night_orders  on_time_orders  avg_delivery_minutes  on_time_pct
         control         13589         10906.0             12.515343    80.256089
   free_delivery         15754         12660.0             12.513584    80.360543

## 7. Day halo before/after, zero-filled assigned-user panel

Code / query:
```python
WITH periods AS (
 SELECT 'before' period,TIMESTAMP '2026-08-03 00:00:00' start_ts,TIMESTAMP '2026-09-28 00:00:00' end_ts
 UNION ALL SELECT 'after',TIMESTAMP '2026-09-28 00:00:00',TIMESTAMP '2026-11-23 00:00:00'),
 night_user AS (SELECT customer_id,bool_or(is_night) had_night FROM orders_clean WHERE since_launch GROUP BY 1),
 day_counts AS (SELECT customer_id,CASE WHEN created_ist<TIMESTAMP '2026-09-28' THEN 'before' ELSE 'after' END period,
 count(*) day_orders FROM orders_dedup_not_test WHERE status='DELIVERED' AND extract(hour FROM created_ist)>=4
 AND created_ist>=TIMESTAMP '2026-08-03 00:00:00' AND created_ist<TIMESTAMP '2026-11-23 00:00:00' GROUP BY 1,2)
 SELECT a.customer_id,a.experiment_group,coalesce(n.had_night,false) had_night,p.period,
 coalesce(d.day_orders,0)::DOUBLE day_orders
 FROM raw_experiment_assignment a CROSS JOIN periods p
 LEFT JOIN night_user n USING(customer_id) LEFT JOIN day_counts d ON d.customer_id=a.customer_id AND d.period=p.period
```

Result:
experiment_group  had_night period  assigned_users  day_orders_per_user
         control      False  after           16476             3.423404
         control      False before           16476             3.403132
         control       True  after            4426             3.413466
         control       True before            4426             3.455038
   free_delivery      False  after           16556             3.451136
   free_delivery      False before           16556             3.395144
   free_delivery       True  after            4542             3.464113
   free_delivery       True before            4542             3.452884
Group overall:
experiment_group period  assigned_users  day_orders_per_user
         control  after           20902             3.421299
         control before           20902             3.414123
   free_delivery  after           21098             3.453929
   free_delivery before           21098             3.407574
After-minus-before by group:
period               after    before  change_after_minus_before
experiment_group                                               
control           3.421299  3.414123                   0.007176
free_delivery     3.453929  3.407574                   0.046355
Group-level DiD (free-control)=0.03917876 day orders/user; customer bootstrap 95% CI [-0.01115828,0.08857346].
Night-user status is selected after launch, so subgroup comparisons are correlational; the group-level DiD is the primary halo evidence.


## 8. Plain-English summary
1. Night AOV free-control is 0.99; customer-bootstrap 95% CI [-4.05, 6.09].
2. Balance: city-stratified pre-order share p=0.001714; statistically detectable after city stratification, though not proof assignment failed; this alone does not prove randomisation failed.
3. Adjusted night-order effect is 0.09672 per user (95% CI 0.06708 to 0.12636); raw was 0.09658.
4. Total delivered orders difference is 0.12921 per user (95% CI 0.06353 to 0.19488); day +0.03263, night +0.09658.
5. Novelty: treatment-by-week slope -0.003375; early-to-late change CI [-0.02776, -0.01632].
6. Cancellation and order-level on-time/minutes by group are reported in section 6.
7. Group-level day-halo DiD is 0.03918 (95% CI -0.01116 to 0.08857); night-user split is correlational.
8. Main caveat: assignment is user-level, while compliance and remaining city/time/demand differences may still affect interpretation.
