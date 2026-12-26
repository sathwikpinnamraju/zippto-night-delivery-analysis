from pathlib import Path
import duckdb
import pandas as pd
import numpy as np

ROOT = Path(__file__).resolve().parent
DB = ROOT / "clean.duckdb"
OUT = ROOT / "dashboard" / "data"
OUT.mkdir(parents=True, exist_ok=True)
con = duckdb.connect(str(DB), read_only=True)

catalog = con.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='main'").fetchdf()
required = {
    'orders_clean': {'order_id','customer_id','created_ist_clean','city_clean_final','store_id','hour_clean','is_night','since_launch','gmv_num','discount_num','delivery_fee_num','promised_minutes_num','delivered_minutes_num'},
    'refunds_clean': {'base_order_id','gmv_num'},
    'raw_experiment_assignment': {'customer_id','experiment_group'},
    'raw_stores': {'store_id','city','night_enabled'},
    'raw_cost_rider_by_hour': {'hour','rider_cost_per_order'},
    'raw_customers': {'customer_id','city'},
}
for table, columns in required.items():
    found = set(catalog.loc[catalog.table_name == table, 'column_name'])
    missing = columns - found
    if missing:
        raise RuntimeError(f"clean.duckdb missing required columns in {table}: {sorted(missing)}")

# Base-order attribution makes refunds share the original order's date, store, hour, city and group.
con.execute("""CREATE OR REPLACE TEMP VIEW dashboard_orders AS
SELECT o.*,a.experiment_group,CAST(o.created_ist_clean AS DATE) order_date,
  CAST(floor(date_diff('day',DATE '2026-09-28',CAST(o.created_ist_clean AS DATE))/7.0)+1 AS INTEGER) week_no,
  CASE WHEN o.hour_clean<4 THEN '00-04' WHEN o.hour_clean<6 THEN '04-06'
       WHEN o.hour_clean<10 THEN '06-10' WHEN o.hour_clean<16 THEN '10-16'
       WHEN o.hour_clean<22 THEN '16-22' ELSE '22-24' END hour_band,
  0.22*(o.gmv_num-o.discount_num)+o.delivery_fee_num net_revenue,
  try_cast(c.rider_cost_per_order AS DOUBLE) rider_cost
FROM orders_clean o
LEFT JOIN raw_experiment_assignment a USING(customer_id)
JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
WHERE o.since_launch""")

# Allocate each enabled store-night's fixed cost evenly to that store-night's delivered night orders.
con.execute("""CREATE OR REPLACE TEMP VIEW night_store_alloc AS
SELECT store_id,order_date,2300.0/count(*) AS allocated_cost
FROM dashboard_orders o JOIN raw_stores s USING(store_id)
WHERE o.is_night AND lower(trim(s.night_enabled))='true'
GROUP BY store_id,order_date""")

# Refunds join to base order ID and inherit all its dashboard dimensions.
con.execute("""CREATE OR REPLACE TEMP VIEW refund_attribution AS
SELECT o.order_date AS date,o.week_no,o.city_clean_final city,o.store_id,o.hour_clean hour_no,o.is_night,o.experiment_group,
       sum(r.gmv_num) refund_gmv
FROM refunds_clean r JOIN dashboard_orders o ON o.order_id=r.base_order_id
GROUP BY 1,2,3,4,5,6,7""")

fact_sql="""WITH agg AS (
 SELECT o.order_date date,o.week_no,o.city_clean_final city,o.store_id,o.hour_clean hour_no,o.hour_band,o.is_night,o.experiment_group,
   count(*) orders,sum(o.gmv_num) gmv,sum(o.discount_num) discount,sum(o.delivery_fee_num) delivery_fee,
   sum(o.net_revenue) net_revenue,sum(o.rider_cost) rider_cost,sum(7.0) packaging,
   sum(CASE WHEN o.delivered_minutes_num<=o.promised_minutes_num THEN 1 ELSE 0 END) ontime_orders,
   sum(coalesce(n.allocated_cost,0)) night_store_cost
 FROM dashboard_orders o LEFT JOIN night_store_alloc n ON n.store_id=o.store_id AND n.order_date=o.order_date AND o.is_night
 GROUP BY 1,2,3,4,5,6,7,8)
SELECT a.date,a.week_no,a.city,a.store_id,a.hour_no AS hour,a.hour_band,a.is_night,a.experiment_group,a.orders,a.gmv,a.discount,a.delivery_fee,a.net_revenue,a.rider_cost,a.packaging,a.ontime_orders,a.night_store_cost,coalesce(r.refund_gmv,0) refund_gmv
FROM agg a LEFT JOIN refund_attribution r
USING(date,week_no,city,store_id,hour_no,is_night,experiment_group)
ORDER BY date,city,store_id,hour_no,is_night,experiment_group"""
fact = con.execute(fact_sql).fetchdf()
fact.to_csv(OUT / 'fact_daily.csv', index=False)

# Materialize a full assigned-user x launch-week grid, retaining zero activity and hashing IDs.
customer_week_sql="""WITH weeks AS (SELECT unnest(generate_series(1,8))::INTEGER week_no),
user_base AS (SELECT a.customer_id,a.experiment_group,coalesce(c.city,'UNKNOWN') city
              FROM raw_experiment_assignment a LEFT JOIN raw_customers c USING(customer_id)),
weekly AS (SELECT customer_id,week_no,count(*) FILTER(WHERE is_night) night_orders
          FROM dashboard_orders GROUP BY 1,2)
SELECT md5(u.customer_id) customer_hash,u.city,u.experiment_group,w.week_no,
       coalesce(x.night_orders,0) night_orders
FROM user_base u CROSS JOIN weeks w LEFT JOIN weekly x USING(customer_id,week_no)
ORDER BY customer_hash,w.week_no"""
customer_week = con.execute(customer_week_sql).fetchdf()
customer_week.to_csv(OUT / 'fact_customer_week.csv', index=False)

exp_week_sql="""WITH weeks AS (SELECT unnest(generate_series(1,8))::INTEGER week_no),
assigned_weeks AS (SELECT a.customer_id,a.experiment_group,w.week_no
  FROM raw_experiment_assignment a CROSS JOIN weeks w),
orders_weekly AS (SELECT o.customer_id,
    CAST(floor(date_diff('day',DATE '2026-09-28',CAST(o.created_ist_clean AS DATE))/7.0)+1 AS INTEGER) week_no,
    count(*) FILTER(WHERE o.is_night) night_orders,
    sum(CASE WHEN o.is_night THEN 0.22*(o.gmv_num-o.discount_num)+o.delivery_fee_num
      -try_cast(c.rider_cost_per_order AS DOUBLE)-7.0 ELSE 0 END) night_margin
  FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
  WHERE o.since_launch AND o.created_ist_clean<TIMESTAMP '2026-11-23 00:00:00'
  GROUP BY 1,2)
SELECT aw.customer_id,aw.experiment_group,aw.week_no,
       coalesce(o.night_orders,0)::DOUBLE night_orders,
       coalesce(o.night_margin,0)::DOUBLE night_margin
FROM assigned_weeks aw LEFT JOIN orders_weekly o
  ON o.customer_id=aw.customer_id AND o.week_no=aw.week_no
ORDER BY aw.customer_id,aw.week_no"""
exp_panel = con.execute(exp_week_sql).fetchdf()
assignment_sizes=(exp_panel.groupby('experiment_group').customer_id.nunique().to_dict())
if assignment_sizes.get('free_delivery') != 21098 or assignment_sizes.get('control') != 20902:
    raise AssertionError(f"Experiment assignment sizes changed: {assignment_sizes}")
weekly_rows=[]
bootstrap_rng=np.random.default_rng(20261221)
bootstrap_reps=10000
for week_no in range(1,9):
    week_panel=exp_panel[exp_panel.week_no==week_no]
    free=week_panel.loc[week_panel.experiment_group=='free_delivery']
    control=week_panel.loc[week_panel.experiment_group=='control']
    free_orders=free.night_orders.to_numpy(dtype=float)
    control_orders=control.night_orders.to_numpy(dtype=float)
    free_mean=float(free_orders.mean())
    control_mean=float(control_orders.mean())
    free_margin=float(free.night_margin.mean())
    control_margin=float(control.night_margin.mean())
    lift=(free_mean/control_mean-1)*100
    boot_lifts=[]
    # Resample assigned customers within group; zeros remain in each bootstrap sample.
    batch_size=100
    for batch_start in range(0,bootstrap_reps,batch_size):
        batch=min(batch_size,bootstrap_reps-batch_start)
        f_idx=bootstrap_rng.integers(0,len(free_orders),size=(batch,len(free_orders)))
        c_idx=bootstrap_rng.integers(0,len(control_orders),size=(batch,len(control_orders)))
        f_means=free_orders[f_idx].mean(axis=1)
        c_means=control_orders[c_idx].mean(axis=1)
        boot_lifts.extend((f_means/c_means-1)*100)
    ci_low,ci_high=np.percentile(boot_lifts,[2.5,97.5])
    weekly_rows.append({
        'week_no':week_no,
        'free_orders_per_user':free_mean,
        'control_orders_per_user':control_mean,
        'lift_pct':lift,
        'lift_ci_low':float(ci_low),
        'lift_ci_high':float(ci_high),
        'free_margin_per_user':free_margin,
        'control_margin_per_user':control_margin,
        'margin_difference_per_user':free_margin-control_margin,
    })
exp_week=pd.DataFrame(weekly_rows)
expected_weekly=np.array([
    [0.108399,0.079370,36.57],
    [0.100341,0.078892,27.19],
    [0.095364,0.085111,12.05],
    [0.090435,0.079035,14.42],
    [0.088302,0.080136,10.19],
    [0.091667,0.081475,12.51],
    [0.087970,0.081858,7.47],
    [0.084226,0.084250,-0.03],
])
actual_weekly=exp_week[['free_orders_per_user','control_orders_per_user','lift_pct']].to_numpy().copy()
actual_weekly[:,2]=np.round(actual_weekly[:,2],2)
if not np.all(np.abs(actual_weekly-expected_weekly)<np.array([0.0005,0.0005,0.0005])):
    raise AssertionError(f"Weekly experiment values differ from expected table:\n{exp_week.to_string(index=False)}")
if abs(exp_week.free_orders_per_user.sum()-0.7467)>=0.0005:
    raise AssertionError(f"Free weekly orders/user sum is {exp_week.free_orders_per_user.sum()}, expected about 0.7467")
if abs(exp_week.control_orders_per_user.sum()-0.6501)>=0.0005:
    raise AssertionError(f"Control weekly orders/user sum is {exp_week.control_orders_per_user.sum()}, expected about 0.6501")
exp_week.to_csv(OUT / 'experiment_weekly.csv', index=False)

# Data-driven checks against requested reference values.
launch_orders = con.execute("SELECT count(*) FROM orders_clean WHERE since_launch").fetchone()[0]
night_orders = con.execute("SELECT count(*) FROM orders_clean WHERE since_launch AND is_night").fetchone()[0]
night_variable_margin = con.execute("""SELECT sum(0.22*(gmv_num-discount_num)+delivery_fee_num)-
  sum(try_cast(c.rider_cost_per_order AS DOUBLE))-sum(7.0)
FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
WHERE o.since_launch AND o.is_night""").fetchone()[0]
# Store cost independently: avoid a cartesian multiplication of store rows and order rows.
enabled_stores = con.execute("SELECT count(*) FROM raw_stores WHERE lower(trim(night_enabled))='true'").fetchone()[0]
last_date = con.execute("SELECT max(CAST(created_ist_clean AS DATE)) FROM orders_clean WHERE since_launch").fetchone()[0]
night_span = con.execute("SELECT date_diff('day',DATE '2026-09-28',?)+1",[last_date]).fetchone()[0]
night_store_cost = 2300.0*enabled_stores*night_span
night_margin_row = night_variable_margin-night_store_cost
night_orders_for_margin = con.execute("SELECT count(*) FROM orders_clean WHERE since_launch AND is_night").fetchone()[0]
night_margin_per_order = night_margin_row/night_orders_for_margin

day_margin_per_order = con.execute("""SELECT (sum(0.22*(gmv_num-discount_num)+delivery_fee_num)-sum(try_cast(c.rider_cost_per_order AS DOUBLE))-sum(7.0))/count(*)
FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
WHERE o.since_launch AND NOT o.is_night""").fetchone()[0]
q2_rows = con.execute("""WITH r AS (SELECT o.city_clean_final city,sum(f.gmv_num) refund_gmv
 FROM refunds_clean f JOIN orders_clean o ON o.order_id=f.base_order_id WHERE o.since_launch GROUP BY 1),
g AS (SELECT city_clean_final city,sum(gmv_num) delivered_gmv FROM orders_clean WHERE since_launch GROUP BY 1)
SELECT g.city,g.delivered_gmv+coalesce(r.refund_gmv,0) net_gmv FROM g LEFT JOIN r USING(city) ORDER BY net_gmv DESC""").fetchall()
repeat = con.execute("""WITH u AS (SELECT customer_id,count(*) n FROM orders_clean WHERE since_launch AND is_night GROUP BY 1)
SELECT count(*) FILTER(WHERE n>=2)::DOUBLE/count(*)*100 FROM u""").fetchone()[0]
on_time = con.execute("""SELECT is_night,count(*) FILTER(WHERE delivered_minutes_num<=promised_minutes_num)::DOUBLE/count(*)*100
FROM orders_clean WHERE since_launch GROUP BY 1""").fetchall()
on_time_map={bool(row[0]):row[1] for row in on_time}

day_store_cost = con.execute("SELECT coalesce(sum(night_store_cost),0) FROM fact WHERE NOT is_night").fetchone()[0]
night_store_cost_fact = con.execute("SELECT coalesce(sum(night_store_cost),0) FROM fact WHERE is_night").fetchone()[0]
city_night_costs = con.execute("SELECT city,sum(night_store_cost) FROM fact WHERE is_night GROUP BY city ORDER BY city").fetchall()
checks=[
 ('Day-row night store cost',day_store_cost,0,0.01),
 ('Night-row store cost',night_store_cost_fact,2060800,0.01),
 ('Hyderabad night store cost',dict(city_night_costs).get('Hyderabad'),515200,0.01),
 ('Gurugram night store cost',dict(city_night_costs).get('Gurugram'),515200,0.01),
 ('Mumbai night store cost',dict(city_night_costs).get('Mumbai'),515200,0.01),
 ('Bengaluru night store cost',dict(city_night_costs).get('Bengaluru'),515200,0.01),
 ('Since-launch delivered orders',launch_orders,173726,0),
 ('Since-launch night orders',night_orders,29343,0),
 ('Night margin total',night_margin_row,-631513.43,0.02),
 ('Night margin per order',night_margin_per_order,-21.52,0.02),
 ('Day margin per order',day_margin_per_order,97.17,0.02),
 ('Night store cost',night_store_cost,2060800,0.01),
 ('Night repeat rate',repeat,85.72,0.02),
 ('Night on-time percent',on_time_map.get(True),80.31,0.02),
 ('Day on-time percent',on_time_map.get(False),66.58,0.02),
]
expected_weekly_checks=[
 (0.108399,0.079370,36.57),(0.100341,0.078892,27.19),
 (0.095364,0.085111,12.05),(0.090435,0.079035,14.42),
 (0.088302,0.080136,10.19),(0.091667,0.081475,12.51),
 (0.087970,0.081858,7.47),(0.084226,0.084250,-0.03),
]
for row,expected in zip(exp_week.itertuples(index=False),expected_weekly_checks):
 checks.extend([
  (f'Experiment week {row.week_no} free orders/user',row.free_orders_per_user,expected[0],0.0005),
  (f'Experiment week {row.week_no} control orders/user',row.control_orders_per_user,expected[1],0.0005),
  (f'Experiment week {row.week_no} lift percent',round(row.lift_pct,2),expected[2],0.0005),
 ])
checks.extend([
 ('Experiment free weekly orders/user sum',exp_week.free_orders_per_user.sum(),0.7467,0.0005),
 ('Experiment control weekly orders/user sum',exp_week.control_orders_per_user.sum(),0.6501,0.0005),
])
print('## Dashboard checks')
check_lines=['# Dashboard data checks','']
failed=[]
for label,actual,expected,tol in checks:
 ok=abs(float(actual)-expected)<=tol
 print(f"{'PASS' if ok else 'FAIL'} {label}: actual={actual} expected={expected} tolerance={tol}")
 check_lines.append(f"- {'PASS' if ok else 'FAIL'} {label}: `{actual}` (expected `{expected}`, tolerance `{tol}`)")
 if not ok: failed.append(label)
print('Q2 net GMV by city:')
check_lines += ['', '## Q2 net GMV by city', '', '| city | net GMV |','|---|---:|']
for city,value in q2_rows:
 print(f"{city}: {value:.2f}")
 check_lines.append(f"| {city} | {value:.2f} |")
check_lines += ['', '## Files', '', f"- `fact_daily.csv`: {len(fact):,} rows", f"- `fact_customer_week.csv`: {len(customer_week):,} rows (hashed IDs only)", f"- `experiment_weekly.csv`: {len(exp_week):,} rows"]
(OUT/'dashboard_checks.md').write_text('\\n'.join(check_lines)+'\\n',encoding='utf-8')
con.close()
if failed:
 raise RuntimeError('Dashboard checks failed: '+', '.join(failed)+'. See dashboard/data/dashboard_checks.md')
print(f"Wrote dashboard CSVs under {OUT}")
print('DONE')



