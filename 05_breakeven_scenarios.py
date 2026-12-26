from pathlib import Path
import duckdb

ROOT=Path(__file__).resolve().parent
con=duckdb.connect(str(ROOT/'clean.duckdb'),read_only=True)
OUT=ROOT/'breakeven.md'
NIGHTS=56
STORE_COST=2300.0
parts=['# Night delivery breakeven analysis','',f'Assumptions: {NIGHTS} nights; store-night cost INR {STORE_COST:,.2f} per enabled store-night.','']

def run(title,sql):
    df=con.execute(sql).fetchdf()
    print(f"\n## {title}\nSQL:\n{sql}\nRESULT:\n{df.to_string(index=False) if len(df) else '(no rows)'}")
    parts.extend([f'## {title}','','SQL:','```sql',sql,'```','','Result:'])
    if len(df):
        cols=list(df.columns)
        parts.extend(['| '+' | '.join(cols)+' |','| '+' | '.join(['---']*len(cols))+' |'])
        for row in df.itertuples(index=False,name=None): parts.append('| '+' | '.join(str(v) for v in row)+' |')
    else: parts.append('(no rows)')
    parts.append('')
    return df

base="""WITH order_cost AS (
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
ORDER BY scope""".replace('56','56').replace('2300.0','2300.0')
city_df=run('1. Night unit economics and break-even orders',base)

store_sql="""WITH x AS (SELECT o.store_id,s.city,count(*) night_orders,
 sum(0.22*(o.gmv_num-o.discount_num)+o.delivery_fee_num-try_cast(c.rider_cost_per_order AS DOUBLE)-7.0) contribution
 FROM orders_clean o JOIN raw_stores s USING(store_id)
 JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
 WHERE o.since_launch AND o.is_night AND lower(trim(s.night_enabled))='true'
 GROUP BY 1,2)
SELECT store_id,city,night_orders,night_orders::DOUBLE/56 orders_per_store_night,
 contribution-56*2300 margin_after_own_store_cost
FROM x ORDER BY margin_after_own_store_cost DESC"""
stores=run('2. Enabled store ranking',store_sql)

scenario_sql="""WITH enabled_by_city AS (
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
ORDER BY CASE scenario WHEN 'status quo' THEN 1 WHEN 'switch off Hyderabad and Gurugram' THEN 2 WHEN 'keep two busiest stores per city (optimistic)' THEN 3 WHEN 'keep two busiest stores per city (conservative)' THEN 4 WHEN 'switch night off everywhere' THEN 5 WHEN 'all users on control pricing (extrapolated)' THEN 6 ELSE 7 END"""
scenario_df=run('3. Scenario what-ifs',scenario_sql)

# Expected-value checks are computed from scenario query output and reported without changing inputs.
def scenario_value(name,column):
    match=scenario_df.loc[scenario_df.scenario==name,column]
    return float(match.iloc[0]) if len(match) else float('nan')
assertions=[
 ('Status quo: net margin',scenario_value('status quo','net_margin'),-631513,1),
 ('Hyderabad/Gurugram off: store cost',scenario_value('switch off Hyderabad and Gurugram','store_cost'),1030400,1),
 ('Hyderabad/Gurugram off: net margin',scenario_value('switch off Hyderabad and Gurugram','net_margin'),-102237,1),
 ('Hyderabad/Gurugram off: change',scenario_value('switch off Hyderabad and Gurugram','change_vs_status_quo'),529276,1),
 ('Keep two optimistic: net margin',scenario_value('keep two busiest stores per city (optimistic)','net_margin'),398887,1),
 ('Keep two optimistic: change',scenario_value('keep two busiest stores per city (optimistic)','change_vs_status_quo'),1030400,1),
 ('Keep two conservative: net margin',scenario_value('keep two busiest stores per city (conservative)','net_margin'),-304635,1),
 ('Keep two conservative: change',scenario_value('keep two busiest stores per city (conservative)','change_vs_status_quo'),326879,1),
 ('Switch off everywhere: change',scenario_value('switch night off everywhere','change_vs_status_quo'),631513,1),
 ('Control extrapolation: net margin',scenario_value('all users on control pricing (extrapolated)','net_margin'),-368266,1),
 ('Free delivery extrapolation: net margin',scenario_value('all users on free_delivery pricing (extrapolated)','net_margin'),-892316,1),
]
assert_rows=[]
for label,value,expected,tolerance in assertions:
    passed=abs(value-expected)<=tolerance
    print(f"{'PASS' if passed else 'FAIL'} {label}: {value:.2f}; expected {expected:.2f} ± {tolerance:.2f}")
    assert_rows.append((label,value,expected,tolerance,passed))
parts.extend(['### Scenario assertions','','| Check | Actual | Expected | Tolerance | Status |','|---|---:|---:|---:|---|'])
for label,value,expected,tolerance,passed in assert_rows:
    parts.append(f"| {label} | {value:.2f} | {expected:.2f} | {tolerance:.2f} | {'PASS' if passed else 'FAIL'} |")
if not all(r[4] for r in assert_rows): raise RuntimeError('Scenario reference assertions failed; see printed checks.')

sensitivity_sql="""WITH economics AS (SELECT count(*) orders,
 sum(0.22*(gmv_num-discount_num)+delivery_fee_num-try_cast(c.rider_cost_per_order AS DOUBLE)-7.0) variable_margin
 FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
 WHERE o.since_launch AND o.is_night),
stores AS (SELECT count(*) FILTER(WHERE lower(trim(night_enabled))='true') enabled FROM raw_stores)
SELECT orders,variable_margin/orders contribution_per_order,
 (2300.0*enabled*56-variable_margin)/(enabled*56*contribution_per_order) extra_orders_per_store_night,
 ((2300.0*enabled*56-variable_margin)/(enabled*56*contribution_per_order))/(orders/(enabled*56))*100 percent_increase_vs_current
FROM economics CROSS JOIN stores"""
run('4. Sensitivity: extra orders needed for break-even',sensitivity_sql)

OUT.write_text('\n'.join(parts)+'\n',encoding='utf-8')
con.close()
print(f'Wrote {OUT}')
print('DONE')
