from pathlib import Path
import duckdb

ROOT=Path(__file__).resolve().parent
con=duckdb.connect(str(ROOT/'clean.duckdb'),read_only=True)
OUT=ROOT/'extras.md'
lines=['# Additional analysis','']
def run(title,sql):
    result=con.execute(sql); cols=[d[0] for d in result.description]; rows=result.fetchall()
    frame=con.execute(sql).fetchdf()
    print(f"\\n## {title}\\nSQL:\\n{sql}\\nRESULT:\\n{frame.to_string(index=False) if len(frame) else '(no rows)'}")
    lines.extend([f'## {title}','','SQL:','```sql',sql,'```','','Result:','| '+' | '.join(frame.columns)+' |\n| '+' | '.join(['---']*len(frame.columns))+' |\n'+'\n'.join('| '+' | '.join(str(v) for v in row)+' |' for row in frame.itertuples(index=False,name=None)) if len(frame) else '(no rows)',''])
    return rows,frame

sql1="""SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END period,count(*) orders,
 avg(delivered_minutes_num) avg_delivered_minutes,
 count(*) FILTER(WHERE delivered_minutes_num<=10)::DOUBLE/count(*)*100 within_10_pct,
 count(*) FILTER(WHERE delivered_minutes_num<=15)::DOUBLE/count(*)*100 within_15_pct,
 count(*) FILTER(WHERE promised_minutes_num=10) promised_10,
 count(*) FILTER(WHERE promised_minutes_num=15) promised_15
FROM orders_clean WHERE since_launch GROUP BY 1 ORDER BY 1"""
_,perf=run('On-time context and promise mix',sql1)
lines.append('Night orders have 15-minute promises; day orders have 10-minute promises according to the measured promised-minute distribution. Rates at both thresholds are shown so the promise mix is visible.\\n')

sql2="""WITH base AS (SELECT CASE
 WHEN upper(trim(coalesce(promo_code,'')))='NIGHT15' THEN 'NIGHT15'
 WHEN upper(trim(coalesce(promo_code,'')))='SAVE15' THEN 'SAVE15'
 WHEN promo_code IS NULL OR trim(promo_code)='' THEN 'no promo' ELSE 'other promo' END promo,
 count(*) orders,sum(discount_num) discount_total,avg(discount_num) discount_per_order
 FROM orders_clean WHERE since_launch AND is_night GROUP BY 1)
SELECT promo,orders,orders::DOUBLE/sum(orders) OVER()*100 share_pct,discount_total,discount_per_order
FROM base ORDER BY promo"""
_,promo=run('Night promo counts, shares and discount per order',sql2)
sql2b="""SELECT count(*) day_orders_using_night15 FROM orders_clean
WHERE since_launch AND NOT is_night AND upper(trim(coalesce(promo_code,'')))='NIGHT15'"""
run('NIGHT15 usage on day orders',sql2b)
sql2c="""SELECT experiment_group,
 CASE WHEN upper(trim(coalesce(promo_code,'')))='NIGHT15' THEN 'NIGHT15'
      WHEN upper(trim(coalesce(promo_code,'')))='SAVE15' THEN 'SAVE15'
      WHEN promo_code IS NULL OR trim(promo_code)='' THEN 'no promo' ELSE 'other promo' END promo,
 count(*) orders,avg(discount_num) discount_per_order
FROM orders_clean o LEFT JOIN raw_experiment_assignment a USING(customer_id)
WHERE since_launch AND is_night GROUP BY 1,2 ORDER BY 1,2"""
run('Night promo split by experiment group',sql2c)

sql3="""WITH costs AS (SELECT count(*) FILTER(WHERE lower(trim(night_enabled))='true') enabled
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
FROM night n CROSS JOIN costs CROSS JOIN bounds CROSS JOIN night15 p"""
run('Night margin per order if NIGHT15 discount were zero (what-if)',sql3)

sql4="""SELECT CASE WHEN extract(hour FROM created_ist)<4 THEN 'night' ELSE 'day' END period,
 count(*) FILTER(WHERE status='CANCELLED') cancelled,
 count(*) FILTER(WHERE status='DELIVERED') delivered,
 count(*) FILTER(WHERE status='CANCELLED')::DOUBLE/count(*) cancellation_rate
FROM orders_dedup_not_test WHERE created_ist>=TIMESTAMP '2026-09-28 00:00:00'
 AND status IN ('CANCELLED','DELIVERED') GROUP BY 1 ORDER BY 1"""
run('Cancelled and delivered counts/rates by period',sql4)
sql4b="""WITH p AS (SELECT a.experiment_group,
 CASE WHEN extract(hour FROM o.created_ist)<4 THEN 'night' ELSE 'day' END period,o.status
 FROM orders_dedup_not_test o JOIN raw_experiment_assignment a USING(customer_id)
 WHERE o.created_ist>=TIMESTAMP '2026-09-28 00:00:00' AND o.status IN ('CANCELLED','DELIVERED'))
SELECT experiment_group,count(*) FILTER(WHERE status='CANCELLED') cancelled,
 count(*) FILTER(WHERE status='DELIVERED') delivered,
 count(*) FILTER(WHERE status='CANCELLED')::DOUBLE/count(*) cancellation_rate
FROM p WHERE period='night' GROUP BY 1 ORDER BY 1"""
run('Night cancellations by experiment group',sql4b)

sql5="""SELECT 'orders_typed delivered non-test raw' stage,count(*) rows FROM orders_typed
 WHERE status='DELIVERED' AND NOT coalesce(try_cast(is_test AS BOOLEAN),false) AND customer_id<>'C_TEST_QA'
UNION ALL SELECT 'orders_dedup_not_test delivered',count(*) FROM orders_dedup_not_test WHERE status='DELIVERED'
UNION ALL SELECT 'orders_clean delivered since launch',count(*) FROM orders_clean WHERE since_launch
UNION ALL SELECT 'all cleaned delivered',count(*) FROM orders_clean"""
run('Promised-minute distribution population consistency',sql5)
lines.append('Explanation: the earlier promised-minute distribution used delivered non-test rows before deduplication and without the since-launch filter. `orders_clean` additionally removes duplicate rows and is since-launch only; the stage counts above show the exact bridge.\\n')

OUT.write_text('\\n'.join(lines)+'\\n',encoding='utf-8')
con.close()
print(f'Wrote {OUT}')
print('DONE')
