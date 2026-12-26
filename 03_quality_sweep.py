from pathlib import Path
import duckdb

ROOT=Path(__file__).resolve().parent
con=duckdb.connect(str(ROOT/'clean.duckdb'),read_only=True)
OUT=ROOT/'sweep.md'

# A single view excludes test rows from all checks in this sweep. Night is derived
# from created_ist because orders_city includes cancelled and other statuses.
con.execute("""CREATE OR REPLACE TEMP VIEW sweep_orders AS
SELECT *,extract(hour FROM created_ist)<4 AS derived_is_night
FROM orders_city
WHERE NOT coalesce(try_cast(is_test AS BOOLEAN),false) AND customer_id<>'C_TEST_QA'""")

parts=[]
def table(df):
    cols=list(df.columns)
    return '\n'.join(['| '+' | '.join(cols)+' |','| '+' | '.join(['---']*len(cols))+' |']+
                    ['| '+' | '.join(str(v) for v in row)+' |' for row in df.itertuples(index=False,name=None)])
def check(title,sql,fix):
    df=con.execute(sql).fetchdf()
    print(f"\n{title}: {len(df)} rows/groups")
    print(df.head(3).to_string(index=False) if len(df) else '(none)')
    parts.append(f"## {title}\n\n- Rows affected/groups: **{len(df):,}**\n- Suggested fix: {fix}\n")
    if len(df): parts.append('Examples:\n\n```text\n'+df.head(3).to_string(index=False)+'\n```\n')
    return df

stats=con.execute("""SELECT min(gmv_num),max(gmv_num),quantile_cont(gmv_num,.001),quantile_cont(gmv_num,.01),
 quantile_cont(gmv_num,.99),quantile_cont(gmv_num,.999) FROM sweep_orders WHERE status<>'REFUNDED'""").fetchone()
print('GMV min, max, p0.1, p1, p99, p99.9:',stats)
parts.append(f"## GMV profile\n\nMin={stats[0]}, max={stats[1]}, p0.1={stats[2]}, p1={stats[3]}, p99={stats[4]}, p99.9={stats[5]}.\n")
check('GMV outliers',f"SELECT order_id,status,gmv,city_clean FROM sweep_orders WHERE status<>'REFUNDED' AND (gmv_num<=0 OR gmv_num>{stats[4]}*5) ORDER BY gmv_num",
      'Review source transactions; correct confirmed entry errors and retain legitimate high-value orders.')

for col in ('delivered_minutes_num','promised_minutes_num'):
    for label,pred in [('zero',f'{col}=0'),('negative',f'{col}<0'),('null',f'{col} IS NULL'),('above 120',f'{col}>120')]:
        check(f'Delivered rows: {col} {label}',f"SELECT order_id,{col},created_at,city_clean FROM sweep_orders WHERE status='DELIVERED' AND {pred}",
              'Validate source duration and units; repair from delivery event records or mark invalid.')
check('Promised minutes distribution',"SELECT promised_minutes_num,count(*) rows FROM sweep_orders WHERE status='DELIVERED' GROUP BY 1 ORDER BY 1",
      'Inspect unusual promise bands against product rules.')
check('Discount greater than GMV on non-refund rows',"SELECT order_id,gmv,discount,promo_code FROM sweep_orders WHERE status<>'REFUNDED' AND discount_num>gmv_num",
      'Check promotion calculation and currency units; change only with source evidence.')
check('Negative discounts',"SELECT order_id,gmv,discount,promo_code FROM sweep_orders WHERE discount_num<0",
      'Check whether values are reversals; model confirmed reversals separately.')

fee=con.execute("""SELECT CASE WHEN o.is_night THEN 'night' ELSE 'day' END period,
 coalesce(a.experiment_group,'unassigned') experiment_group,o.delivery_fee_num delivery_fee,count(*) rows
 FROM orders_clean o LEFT JOIN raw_experiment_assignment a USING(customer_id)
 WHERE o.since_launch GROUP BY 1,2,3 ORDER BY 1,2,3""").fetchdf()
print('\nDelivery fee values since launch by period and experiment group:\n'+fee.to_string(index=False))
parts.append('## Delivery fee values since launch\n\n'+table(fee)+'\n\n- Suggested fix: compare against period and experiment fee policy; retain valid pricing.')

promises=con.execute("""SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END period,city_clean_final city,promised_minutes_num,count(*) rows
 FROM orders_clean WHERE since_launch AND promised_minutes_num IN (10,15) GROUP BY 1,2,3 ORDER BY 1,2,3""").fetchdf()
print('\nPromised minutes 10/15 by city and period:\n'+promises.to_string(index=False))
parts.append('## Promised minutes by city and night/day\n\n'+table(promises)+'\n')
ontime=con.execute("""SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END period,promised_minutes_num,count(*) rows,
 count(*) FILTER(WHERE delivered_minutes_num<=promised_minutes_num) ontime,
 count(*) FILTER(WHERE delivered_minutes_num<=promised_minutes_num)::DOUBLE/count(*)*100 ontime_pct
 FROM orders_clean WHERE since_launch AND promised_minutes_num IN (10,15) GROUP BY 1,2 ORDER BY 1,2""").fetchdf()
print('\nOn-time by period and promise:\n'+ontime.to_string(index=False))
parts.append('## On-time by night/day and promised minutes\n\n'+table(ontime)+'\n')
if len(ontime):
    parts.append('Compare on-time rates within each promise band before attributing an aggregate night/day difference to promise length.\n')

check('Store city vs mapped order city',"""SELECT o.order_id,o.store_id,s.city store_city,o.city_clean mapped_order_city
 FROM sweep_orders o JOIN raw_stores s USING(store_id) WHERE o.city_clean IS DISTINCT FROM s.city""",
 'Validate store master city and canonical mapping; preserve raw values for audit.')
check('Rider city vs mapped order city',"""SELECT o.order_id,o.rider_id,r.city rider_city,o.city_clean mapped_order_city
 FROM sweep_orders o JOIN raw_riders r USING(rider_id) WHERE o.city_clean IS DISTINCT FROM r.city""",
 'Validate rider assignment and canonical city mapping.')
check('Order before customer signup',"""SELECT o.order_id,o.customer_id,o.created_ist,c.signup_date FROM sweep_orders o
 JOIN raw_customers c USING(customer_id) WHERE CAST(o.created_ist AS DATE)<try_cast(c.signup_date AS DATE)""",
 'Check timezone interpretation and signup source against authoritative records.')
check('Customer city vs order city',"""SELECT o.order_id,o.customer_id,c.city customer_city,o.city_clean order_city FROM sweep_orders o
 JOIN raw_customers c USING(customer_id) WHERE o.city_clean IS DISTINCT FROM c.city""",
 'Confirm whether customer city is home/signup city or delivery city before treating this as an error.')
check('Promo missing with positive discount',"SELECT order_id,promo_code,discount,gmv FROM sweep_orders WHERE promo_code IS NULL AND discount_num>0",
 'Recover promo attribution from events if available; otherwise retain discount and mark attribution missing.')
check('Promo set with zero discount',"SELECT order_id,promo_code,discount,gmv FROM sweep_orders WHERE promo_code IS NOT NULL AND trim(promo_code)<>'' AND discount_num=0",
 'Check whether code was valid, informational, or rejected.')
promos=con.execute("SELECT promo_code,count(*) rows FROM sweep_orders GROUP BY 1 ORDER BY rows DESC,promo_code").fetchdf()
print('\nDistinct promo codes and counts:\n'+promos.to_string(index=False))
parts.append('## Distinct promo_code values\n\n'+table(promos)+'\n')
check('Order ID format anomalies',"""SELECT order_id,status,customer_id FROM sweep_orders
 WHERE NOT regexp_matches(order_id,'^(O[0-9]{7}(-R)?|T[0-9]{7})$')""",
 'Validate identifier generation; preserve raw IDs and map confirmed aliases only.')
check('Refund exceeds base GMV',"""WITH base AS (SELECT order_id,gmv_num,row_number() OVER(PARTITION BY order_id ORDER BY (source_system='app') DESC) rn
 FROM orders_city WHERE status='DELIVERED' AND NOT coalesce(try_cast(is_test AS BOOLEAN),false) AND customer_id<>'C_TEST_QA')
 SELECT r.order_id refund_id,regexp_replace(r.order_id,'-R$','') base_id,r.gmv refund_gmv,b.gmv_num base_gmv
 FROM sweep_orders r LEFT JOIN base b ON b.order_id=regexp_replace(r.order_id,'-R$','') AND b.rn=1
 WHERE r.order_id LIKE '%-R' AND abs(r.gmv_num)>b.gmv_num""",
 'Validate refund/base linkage and amount semantics; inspect full or partial refund policy.')
check('Unexpected statuses',"SELECT order_id,status,created_at FROM sweep_orders WHERE status NOT IN ('DELIVERED','REFUNDED','CANCELLED')",
 'Define new status meanings before mapping them; retain source status.')
check('Timestamps outside expected IST range',"""SELECT order_id,created_at,created_ist,status FROM sweep_orders
 WHERE CAST(created_ist AS DATE)<DATE '2026-08-03' OR CAST(created_ist AS DATE)>DATE '2026-11-23'""",
 'Check source timezone conversion and extract boundaries against source evidence.')
check('Cancelled orders night/day since launch',"""SELECT CASE WHEN derived_is_night THEN 'night' ELSE 'day' END period,count(*) rows
 FROM sweep_orders WHERE status='CANCELLED' AND created_ist>=TIMESTAMP '2026-09-28 00:00:00' GROUP BY 1 ORDER BY 1""",
 'This is a descriptive split; exclude cancelled orders from delivered-order metrics.')

OUT.write_text('# Additional data-quality sweep\n\n'+'\n'.join(parts)+'\n',encoding='utf-8')
con.close()
print(f'Wrote {OUT}')
print('DONE')
