from pathlib import Path
import argparse
import contextlib
import io
import math
import sys
import duckdb

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "clean.duckdb"
LOG_PATH = ROOT / "clean_run.txt"
M1_PATH = ROOT / "m1_table.md"

parser = argparse.ArgumentParser(description="Build auditable cleaning stages; diagnosis stops before dedupe.")
parser.add_argument("--diagnose-only", action="store_true", help="Build raw/typed/city stages and diagnostics, then stop before choosing a dedupe survivor.")
args = parser.parse_args()

class Tee:
    def __init__(self, *streams): self.streams = streams
    def write(self, text):
        for stream in self.streams: stream.write(text); stream.flush()
    def flush(self):
        for stream in self.streams: stream.flush()

with LOG_PATH.open("w", encoding="utf-8") as log, contextlib.redirect_stdout(Tee(sys.__stdout__, log)):
    # Redirect stderr from DuckDB/Python too, so a failure is captured in clean_run.txt.
    with contextlib.redirect_stderr(Tee(sys.__stderr__, log)):
        con = duckdb.connect(str(DB_PATH))

        def query(title, sql, limit=3):
            result = con.execute(sql)
            names = [d[0] for d in result.description]
            rows = result.fetchall()
            print(f"\n## {title}\nrows returned: {len(rows)}")
            for row in rows[:limit]: print(dict(zip(names, row)))
            if not rows: print("(none)")
            return rows

        def table_count(name):
            return con.execute(f"SELECT count(*) FROM {name}").fetchone()[0]

        def count_rows(sql):
            return con.execute(sql).fetchone()[0]

        source_files = {
            "orders": "orders.csv", "customers": "customers.csv", "stores": "stores.csv",
            "riders": "riders.csv", "experiment_assignment": "experiment_assignment.csv",
            "cost_rider_by_hour": "cost_rider_by_hour.csv",
        }
        for table, filename in source_files.items():
            csv_path = str(ROOT / filename).replace("'", "''")
            con.execute(f"CREATE OR REPLACE TABLE raw_{table} AS SELECT * FROM read_csv('{csv_path}', header=true, all_varchar=true)")
            print(f"raw_{table}: {table_count('raw_' + table):,} rows; raw columns all VARCHAR")

        con.execute("""CREATE OR REPLACE TABLE orders_typed AS
        SELECT *, try_cast(gmv AS DOUBLE) AS gmv_num,
          try_cast(discount AS DOUBLE) AS discount_num,
          try_cast(delivery_fee AS DOUBLE) AS delivery_fee_num,
          try_cast(promised_minutes AS DOUBLE) AS promised_minutes_num,
          try_cast(delivered_minutes AS DOUBLE) AS delivered_minutes_num,
          CASE
            WHEN regexp_matches(created_at, '[zZ]$') THEN
              (try_cast(replace(replace(created_at, 'T', ' '), 'Z', '') AS TIMESTAMP) AT TIME ZONE 'UTC') AT TIME ZONE 'Asia/Kolkata'
            WHEN regexp_matches(created_at, '[+-][0-9]{2}:[0-9]{2}$') THEN
              try_cast(created_at AS TIMESTAMPTZ) AT TIME ZONE 'Asia/Kolkata'
            ELSE try_cast(created_at AS TIMESTAMP)
          END AS created_ist
        FROM raw_orders""")
        print(f"\nTimestamp conversion: raw_orders {table_count('raw_orders'):,} -> orders_typed {table_count('orders_typed'):,} rows")
        print("Policy: Z is parsed as UTC then converted to Asia/Kolkata; explicit numeric offsets are respected; no-offset values are treated as IST as requested.")

        # Keep the raw input and conversion result in DuckDB for review.
        con.execute("""CREATE OR REPLACE TABLE timestamp_pair_evidence AS
        SELECT a.order_id, a.source_system AS source_a, b.source_system AS source_b,
               a.created_at AS raw_a, b.created_at AS raw_b,
               a.created_ist AS ist_a, b.created_ist AS ist_b,
               date_diff('second', a.created_ist, b.created_ist) / 60.0 AS difference_minutes
        FROM orders_typed a JOIN orders_typed b USING (order_id)
        WHERE a.source_system <> b.source_system AND a.source_system < b.source_system""")
        query("Cross-source duplicate timestamp difference distribution (minutes)", "SELECT difference_minutes, count(*) AS pairs FROM timestamp_pair_evidence GROUP BY 1 ORDER BY 1", 1000)
        query("Three cross-source timestamp pair examples", "SELECT * FROM timestamp_pair_evidence ORDER BY order_id LIMIT 3")
        query("Pre-launch IST hour histogram by source", """SELECT source_system, extract(hour FROM created_ist) AS ist_hour, count(*) AS rows
          FROM orders_typed WHERE created_ist < TIMESTAMP '2026-09-28 00:00:00'
          GROUP BY 1,2 ORDER BY 1,2""", 1000)

        con.execute("""CREATE OR REPLACE TABLE orders_city AS SELECT *,
          CASE lower(trim(city))
            WHEN 'bombay' THEN 'Mumbai'
            WHEN 'blr' THEN 'Bengaluru' WHEN 'bangalore' THEN 'Bengaluru' WHEN 'bengaluru' THEN 'Bengaluru'
            WHEN 'gurgaon' THEN 'Gurugram' WHEN 'gurugram' THEN 'Gurugram'
            WHEN 'hyd' THEN 'Hyderabad' WHEN 'hyderabad' THEN 'Hyderabad'
            WHEN 'mumbai' THEN 'Mumbai'
            ELSE NULL END AS city_clean
          FROM orders_typed""")
        print(f"\nCity normalization: orders_typed {table_count('orders_typed'):,} -> orders_city {table_count('orders_city'):,} rows")
        query("City map verification", "SELECT city_clean, count(*) AS rows FROM orders_city GROUP BY 1 ORDER BY 1", 10)
        query("Unmapped city rows (must be zero)", "SELECT order_id, city FROM orders_city WHERE city_clean IS NULL", 3)

        # Refund rows are linked from orders_typed before any dedupe. The '-R' suffix is preserved as its own order_id.
        con.execute("""CREATE OR REPLACE TABLE refunds_linked_raw AS
        SELECT r.*, regexp_replace(r.order_id, '-R$', '') AS base_order_id,
               b.order_id AS matched_base_order_id, b.status AS base_status,
               b.created_ist AS base_created_ist, b.city AS base_city, b.city_clean AS base_city_clean,
               CASE WHEN b.order_id IS NULL THEN TRUE ELSE FALSE END AS no_base_order,
               CASE WHEN b.order_id IS NOT NULL AND b.status <> 'DELIVERED' THEN TRUE ELSE FALSE END AS base_not_delivered,
               CASE WHEN b.order_id IS NOT NULL AND extract(hour FROM r.created_ist) <> extract(hour FROM b.created_ist) THEN TRUE ELSE FALSE END AS different_hour,
               CASE WHEN b.order_id IS NOT NULL AND r.city_clean <> b.city_clean THEN TRUE ELSE FALSE END AS different_city
        FROM orders_city r LEFT JOIN orders_city b
          ON b.order_id = regexp_replace(r.order_id, '-R$', '')
        WHERE regexp_matches(r.order_id, '-R$') OR r.status = 'REFUNDED'""")
        query("Refund linkage summary from pre-dedupe rows", """SELECT count(*) AS refund_rows,
          count(*) FILTER (WHERE no_base_order) AS no_base_order,
          count(*) FILTER (WHERE base_not_delivered) AS base_not_delivered,
          count(*) FILTER (WHERE different_hour) AS different_hour,
          count(*) FILTER (WHERE different_city) AS different_city
          FROM refunds_linked_raw""", 1)
        query("Refund rows without base, nondelivered base, hour or city mismatch", """SELECT order_id, base_order_id, status, base_status,
          created_at, city_clean, base_created_ist, base_city_clean,
          no_base_order, base_not_delivered, different_hour, different_city
          FROM refunds_linked_raw WHERE no_base_order OR base_not_delivered OR different_hour OR different_city
          ORDER BY order_id""", 3)
        query("Duplicate refund IDs", """SELECT order_id, count(*) AS rows
          FROM refunds_linked_raw GROUP BY order_id HAVING count(*) > 1 ORDER BY rows DESC, order_id""", 3)

        # Compare all duplicate columns after timezone/city normalization. Do not select a survivor here.
        con.execute("""CREATE OR REPLACE TABLE duplicate_groups AS
          SELECT order_id, count(*) AS rows_in_group,
            bool_or(try_cast(is_test AS BOOLEAN) OR customer_id='C_TEST_QA') AS test_group,
            bool_or(status='REFUNDED' OR gmv_num < 0) AS refund_group,
            count(DISTINCT source_system) AS source_count
          FROM orders_city GROUP BY order_id HAVING count(*) > 1""")
        con.execute("""CREATE OR REPLACE VIEW duplicate_compare_text AS
          SELECT order_id, customer_id::VARCHAR customer_id, store_id::VARCHAR store_id,
            rider_id::VARCHAR rider_id, city_clean::VARCHAR city_clean,
            created_ist::VARCHAR created_ist, source_system::VARCHAR source_system,
            status::VARCHAR status, gmv_num::VARCHAR gmv_num, discount_num::VARCHAR discount_num,
            delivery_fee_num::VARCHAR delivery_fee_num, promo_code::VARCHAR promo_code,
            promised_minutes_num::VARCHAR promised_minutes_num,
            delivered_minutes_num::VARCHAR delivered_minutes_num, is_test::VARCHAR is_test
          FROM orders_city""")
        con.execute("""CREATE OR REPLACE TABLE duplicate_column_differences AS
          SELECT order_id, column_name, count(DISTINCT value) AS distinct_values
          FROM duplicate_compare_text UNPIVOT (value FOR column_name IN
            (customer_id, store_id, rider_id, city_clean, created_ist, source_system, status, gmv_num,
             discount_num, delivery_fee_num, promo_code, promised_minutes_num, delivered_minutes_num, is_test))
          WHERE order_id IN (SELECT order_id FROM duplicate_groups)
          GROUP BY order_id, column_name HAVING count(DISTINCT value) > 1""")
        print(f"\nDuplicate order_id groups: {table_count('duplicate_groups'):,}; rows in groups: " +
              str(con.execute('SELECT coalesce(sum(rows_in_group),0) FROM duplicate_groups').fetchone()[0]))
        query("Duplicate groups with zero differences after timezone and city normalization", """SELECT count(*) AS groups_zero_differences
          FROM duplicate_groups d WHERE NOT EXISTS
            (SELECT 1 FROM duplicate_column_differences x WHERE x.order_id=d.order_id)""", 1)
        query("Columns differing among duplicate copies", """SELECT column_name, count(DISTINCT order_id) AS groups_differing
          FROM duplicate_column_differences GROUP BY 1 ORDER BY 1""", 30)
        query("Three examples of remaining duplicate conflicts", """SELECT order_id,column_name,distinct_values
          FROM duplicate_column_differences ORDER BY order_id,column_name LIMIT 3""")
        query("Duplicate groups: test/refund/same-source/cross-source", """SELECT
          count(*) FILTER(WHERE test_group) test_groups,
          count(*) FILTER(WHERE refund_group) refund_groups,
          count(*) FILTER(WHERE source_count=1) same_source_groups,
          count(*) FILTER(WHERE source_count>1) cross_source_groups FROM duplicate_groups""", 1)

        # Copies are duplicate ingestions: after normalized timestamp and city checks, remaining
        # differences are source_system only in the verified cases. Keep app because it is the
        # native customer app record; retain -R refund IDs as distinct order IDs from their bases.
        con.execute("""CREATE OR REPLACE TABLE orders_dedup AS
          SELECT * EXCLUDE(rn) FROM (
            SELECT *, row_number() OVER(PARTITION BY order_id
              ORDER BY (source_system='app') DESC, created_ist, source_system) rn
            FROM orders_city
          ) WHERE rn=1""")
        print(f"\nDedupe: {table_count('orders_city'):,} -> orders_dedup {table_count('orders_dedup'):,}")

        # Classify broad numeric flags and verify whether all non-refund cases are test rows.
        query("Non-refund impossible-value confirmation", """SELECT
          count(*) FILTER(WHERE status<>'REFUNDED' AND
            (gmv_num<0 OR discount_num<0 OR delivery_fee_num<0 OR promised_minutes_num<=0 OR delivered_minutes_num<0 OR discount_num>gmv_num)) AS nonrefund_flagged,
          count(*) FILTER(WHERE status<>'REFUNDED' AND
            (gmv_num<0 OR discount_num<0 OR delivery_fee_num<0 OR promised_minutes_num<=0 OR delivered_minutes_num<0 OR discount_num>gmv_num)
            AND (try_cast(is_test AS BOOLEAN) OR customer_id='C_TEST_QA')) AS flagged_test_rows,
          count(*) FILTER(WHERE status<>'REFUNDED' AND
            (gmv_num<0 OR discount_num<0 OR delivery_fee_num<0 OR promised_minutes_num<=0 OR delivered_minutes_num<0 OR discount_num>gmv_num)
            AND NOT (try_cast(is_test AS BOOLEAN) OR customer_id='C_TEST_QA')) AS flagged_non_test_rows
          FROM orders_typed""", 1)
        con.execute("CREATE OR REPLACE TABLE orders_dedup_not_test AS SELECT * FROM orders_dedup WHERE NOT try_cast(is_test AS BOOLEAN) AND customer_id<>'C_TEST_QA'")
        print(f"Test removal: {table_count('orders_dedup'):,} -> orders_dedup_not_test {table_count('orders_dedup_not_test'):,}")

        # Link refunds after dedupe. The refund ID remains suffixed -R, the base order ID does not.
        con.execute("""CREATE OR REPLACE TABLE refunds_linked AS
          SELECT r.*, regexp_replace(r.order_id,'-R$','') AS base_order_id,
            b.order_id AS matched_base_order_id,b.status AS base_status,
            b.created_ist AS base_created_ist,b.city_clean AS base_city_clean,
            extract(hour FROM b.created_ist) AS base_hour,
            CASE WHEN b.order_id IS NULL THEN 0 ELSE 1 END AS base_match_count
          FROM orders_dedup_not_test r
          LEFT JOIN orders_dedup_not_test b ON b.order_id=regexp_replace(r.order_id,'-R$','')
          WHERE regexp_matches(r.order_id,'-R$') OR r.status='REFUNDED'""")
        query("Refund base link validation", """SELECT count(*) refund_rows,
          count(*) FILTER(WHERE base_match_count=0) no_base,
          count(*) FILTER(WHERE base_match_count<>1) not_exactly_one_base,
          count(*) FILTER(WHERE base_status<>'DELIVERED') base_not_delivered
          FROM refunds_linked""", 1)
        query("Refund offset from base order (hours)", """SELECT date_diff('second',base_created_ist,created_ist)/3600.0 AS hours_after_base,count(*) rows
          FROM refunds_linked WHERE base_match_count=1 GROUP BY 1 ORDER BY 1""", 100)
        query("Refund examples with base attributes", """SELECT order_id,base_order_id,base_created_ist,base_hour,base_city_clean
          FROM refunds_linked WHERE base_match_count=1 ORDER BY order_id LIMIT 3""")

        con.execute("""CREATE OR REPLACE TABLE refunds_clean AS
          SELECT r.*, r.base_created_ist AS created_ist_clean,
            r.base_hour AS hour_clean, r.base_city_clean AS city_clean_base
          FROM refunds_linked r WHERE r.base_match_count=1""")
        con.execute("""CREATE OR REPLACE TABLE orders_clean AS
          SELECT *, created_ist AS created_ist_clean, extract(hour FROM created_ist) AS hour_clean,
            city_clean AS city_clean_final,
            (extract(hour FROM created_ist)>=0 AND extract(hour FROM created_ist)<4) AS is_night,
            (created_ist>=TIMESTAMP '2026-09-28 00:00:00') AS since_launch
          FROM orders_dedup_not_test WHERE status='DELIVERED'""")
        print(f"\norders_clean rows: {table_count('orders_clean'):,}; refunds_clean rows: {table_count('refunds_clean'):,}")

        # Part B diagnostics: disabled stores, pre-launch hour window, calendar nights, experiment balance.
        query("Night orders at disabled stores, split pre/post launch", """SELECT
          CASE WHEN o.created_ist<TIMESTAMP '2026-09-28 00:00:00' THEN 'pre-launch' ELSE 'since-launch' END period,
          count(*) AS night_orders
          FROM orders_clean o JOIN raw_stores s USING(store_id)
          WHERE o.is_night AND lower(s.night_enabled)='false'
          GROUP BY 1 ORDER BY 1""", 10)
        query("Pre-launch 00:00-04:59 IST rows by status/test/store enabled", """SELECT
          o.status, try_cast(o.is_test AS BOOLEAN) AS is_test,
          lower(s.night_enabled) AS night_enabled, count(*) AS rows
          FROM orders_typed o LEFT JOIN raw_stores s USING(store_id)
          WHERE o.created_ist<TIMESTAMP '2026-09-28 00:00:00'
            AND extract(hour FROM o.created_ist) BETWEEN 0 AND 4
          GROUP BY 1,2,3 ORDER BY 1,2,3""", 100)
        query("Calendar nights since launch and last night date in data", """WITH dates AS (
          SELECT DISTINCT CAST(created_ist AS DATE) d FROM orders_clean
          WHERE created_ist>=TIMESTAMP '2026-09-28 00:00:00' AND is_night)
          SELECT count(*) AS dates_with_night_orders,max(d) AS last_night_date,
            date_diff('day',DATE '2026-09-28',max(d))+1 AS calendar_nights_through_last_data_date
          FROM dates""", 1)

        # Assignment denominator includes every assigned user, including users with zero pre-launch orders.
        query("Experiment assignment group sizes", """SELECT experiment_group,count(*) AS assigned_users
          FROM raw_experiment_assignment GROUP BY 1 ORDER BY 1""", 10)
        query("Pre-launch assigned-user order balance, including zero-order users", """WITH per_user AS (
          SELECT a.customer_id,a.experiment_group,count(o.order_id) AS pre_orders
          FROM raw_experiment_assignment a LEFT JOIN orders_clean o
            ON o.customer_id=a.customer_id AND o.created_ist<TIMESTAMP '2026-09-28 00:00:00'
          GROUP BY 1,2)
          SELECT experiment_group,count(*) assigned_users,sum(pre_orders) prelaunch_orders,
            avg(pre_orders) orders_per_assigned_user,
            count(*) FILTER(WHERE pre_orders>0) ordering_users,
            count(*) FILTER(WHERE pre_orders>0)::DOUBLE/count(*) share_ordered
          FROM per_user GROUP BY 1 ORDER BY 1""", 10)
        balance=con.execute("""WITH per_user AS (
          SELECT a.customer_id,a.experiment_group,count(o.order_id) AS pre_orders
          FROM raw_experiment_assignment a LEFT JOIN orders_clean o
            ON o.customer_id=a.customer_id AND o.created_ist<TIMESTAMP '2026-09-28 00:00:00'
          GROUP BY 1,2)
          SELECT experiment_group,count(*) n,count(*) FILTER(WHERE pre_orders>0) successes FROM per_user GROUP BY 1 ORDER BY 1""").fetchall()
        if len(balance)==2:
          (g0,n0,x0),(g1,n1,x1)=balance
          p0=x0/n0 if n0 else 0.0; p1=x1/n1 if n1 else 0.0
          pooled=(x0+x1)/(n0+n1)
          se=math.sqrt(pooled*(1-pooled)*(1/n0+1/n1)) if 0<pooled<1 else 0.0
          z=(p1-p0)/se if se else 0.0
          pvalue=math.erfc(abs(z)/math.sqrt(2))
          print(f"\nPre-launch two-proportion z-test: {g1} vs {g0}; proportions={p1:.8f},{p0:.8f}; z={z:.6f}; two-sided p={pvalue:.8g}")
        query("Pre-launch ordering share by experiment group and city", """WITH per_user AS (
          SELECT a.customer_id,a.experiment_group,c.city,count(o.order_id) AS pre_orders
          FROM raw_experiment_assignment a JOIN raw_customers c USING(customer_id)
          LEFT JOIN orders_clean o ON o.customer_id=a.customer_id AND o.created_ist<TIMESTAMP '2026-09-28 00:00:00'
          GROUP BY 1,2,3)
          SELECT experiment_group,city,count(*) assigned_users,
            count(*) FILTER(WHERE pre_orders>0) ordering_users,
            count(*) FILTER(WHERE pre_orders>0)::DOUBLE/count(*) share_ordered
          FROM per_user GROUP BY 1,2 ORDER BY city,experiment_group""", 20)
        city_balance=con.execute("""WITH per_user AS (
          SELECT a.customer_id,a.experiment_group,c.city,count(o.order_id) AS pre_orders
          FROM raw_experiment_assignment a JOIN raw_customers c USING(customer_id)
          LEFT JOIN orders_clean o ON o.customer_id=a.customer_id AND o.created_ist<TIMESTAMP '2026-09-28 00:00:00'
          GROUP BY 1,2,3)
          SELECT city,experiment_group,count(*) n,count(*) FILTER(WHERE pre_orders>0) successes
          FROM per_user GROUP BY 1,2 ORDER BY city,experiment_group""").fetchall()
        by_city={}
        for city,group,n,successes in city_balance:
          by_city.setdefault(city,{})[group]=(n,successes)
        for city,groups in sorted(by_city.items()):
          if len(groups)!=2: continue
          (g0,(n0,x0)),(g1,(n1,x1))=sorted(groups.items())
          pooled=(x0+x1)/(n0+n1); se=math.sqrt(pooled*(1-pooled)*(1/n0+1/n1)) if 0<pooled<1 else 0
          z=((x1/n1)-(x0/n0))/se if se else 0
          print(f"City {city} pre-launch two-proportion z-test ({g1} vs {g0}): z={z:.6f}, two-sided p={math.erfc(abs(z)/math.sqrt(2)):.8g}")

        # Requested source definitions are printed verbatim from the files.
        print("\nDefinitions from questions.md / README.md / cost_sheet.json:")
        for filename, needles in {
          "questions.md": ["on-time", "repeat rate", "Night =", "Since launch =", "Refunds are separate"],
          "README.md": ["refunds (negative rows", "UTC and IST timestamps mixed"],
          "cost_sheet.json": ["gross_margin_on_goods", "packaging_cost_per_order", "night_store_cost_per_store_per_night_inr", "Net revenue ="]
        }.items():
          for line in (ROOT/filename).read_text(encoding="utf-8-sig").splitlines():
            if any(term.lower() in line.lower() for term in needles): print(f"{filename}: {line}")

        # Store-night coverage: date range derives from the cleaned order timestamps.
        query("night_enabled raw text values", "SELECT night_enabled,count(*) stores FROM raw_stores GROUP BY 1 ORDER BY 1", 10)
        query("post-launch night orders by store and flag", """SELECT o.store_id,s.night_enabled,count(*) night_orders
          FROM orders_clean o JOIN raw_stores s USING(store_id)
          WHERE o.since_launch AND o.is_night GROUP BY 1,2 ORDER BY 1""", 100)
        query("number of enabled stores", "SELECT count(*) enabled_stores FROM raw_stores WHERE lower(trim(night_enabled))='true'", 1)
        query("enabled store-nights with zero orders", """WITH bounds AS (
          SELECT DATE '2026-09-28' launch_date,max(CAST(created_ist_clean AS DATE)) last_date FROM orders_clean),
          calendar AS (SELECT unnest(generate_series(launch_date,last_date,INTERVAL 1 DAY))::DATE night_date FROM bounds),
          enabled AS (SELECT store_id FROM raw_stores WHERE lower(trim(night_enabled))='true'),
          all_store_nights AS (SELECT e.store_id,c.night_date FROM enabled e CROSS JOIN calendar c),
          used AS (SELECT store_id,CAST(created_ist_clean AS DATE) night_date,count(*) n FROM orders_clean
                   WHERE is_night AND since_launch GROUP BY 1,2)
          SELECT count(*) FILTER(WHERE coalesce(u.n,0)=0) zero_order_store_nights,count(*) total_enabled_store_nights
          FROM all_store_nights a LEFT JOIN used u USING(store_id,night_date)""", 1)

        # Refunds are assigned to base order city/date/hour. This rollup preserves the negative GMV sign.
        con.execute("""CREATE OR REPLACE VIEW refund_by_base AS SELECT
          base_order_id,base_city_clean AS city,CAST(base_created_ist AS DATE) base_date,
          extract(hour FROM base_created_ist) base_hour,sum(gmv_num) refund_gmv
          FROM refunds_clean GROUP BY 1,2,3,4""")
        # Fix Q2: only refunds attached to since-launch base orders are deducted.
        answer_specs=[
          ("Q2 Net GMV by city since launch", """WITH r AS (
            SELECT city,sum(refund_gmv) refund_gmv FROM refund_by_base
            WHERE base_date>=DATE '2026-09-28' GROUP BY 1),
            g AS (SELECT city_clean_final city,sum(gmv_num) delivered_gmv FROM orders_clean WHERE since_launch GROUP BY 1)
            SELECT g.city,g.delivered_gmv+coalesce(r.refund_gmv,0) net_gmv
            FROM g LEFT JOIN r USING(city) ORDER BY net_gmv DESC"""),
          ("Q3 Night share of orders since launch", """SELECT count(*) FILTER(WHERE is_night)::DOUBLE/count(*)*100 night_order_share_pct
            FROM orders_clean WHERE since_launch"""),
          ("Q4 AOV night vs day since launch", """SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END period,avg(gmv_num) aov
            FROM orders_clean WHERE since_launch GROUP BY 1 ORDER BY 1"""),
          ("Q5 On-time percent night vs day since launch", """SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END period,
            count(*) FILTER(WHERE delivered_minutes_num<=promised_minutes_num)::DOUBLE/count(*)*100 on_time_pct
            FROM orders_clean WHERE since_launch GROUP BY 1 ORDER BY 1"""),
          ("Q9 Refund rate night vs day since launch", """WITH refunds AS (
            SELECT CASE WHEN base_hour<4 THEN 'night' ELSE 'day' END period,sum(refund_gmv) refund_gmv
            FROM refund_by_base WHERE base_date>=DATE '2026-09-28' GROUP BY 1),
            gross AS (SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END period,sum(gmv_num) gmv
            FROM orders_clean WHERE since_launch GROUP BY 1)
            SELECT g.period,abs(coalesce(r.refund_gmv,0))/g.gmv*100 refunded_gmv_pct
            FROM gross g LEFT JOIN refunds r USING(period) ORDER BY 1""")
        ]
        answers=[]
        for question,sql in answer_specs:
          result=con.execute(sql); cols=[d[0] for d in result.description]; rows=result.fetchall()
          rendered='; '.join(', '.join(f"{c}={v}" for c,v in zip(cols,row)) for row in rows)
          print(f"\n{question}\nSQL: {sql}\nAnswer: {rendered}")
          answers.append((question,rendered,sql))

        q6_sql="""WITH night_count AS (SELECT count(DISTINCT CAST(created_ist_clean AS DATE)) n FROM orders_clean WHERE since_launch AND is_night),
          enabled AS (SELECT count(*) n FROM raw_stores WHERE lower(trim(night_enabled))='true'),
          costs AS (SELECT (SELECT gross_margin_on_goods FROM (SELECT 0.22 gross_margin_on_goods)) gm,
            (SELECT 7.0 packaging_cost) packaging,(SELECT 2300.0 store_night_cost) store_night),
          base AS (SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END period,count(*) orders,
            sum(gmv_num) gmv,sum(discount_num) discount,sum(0.22*(gmv_num-discount_num)+delivery_fee_num) net_revenue,
            sum(try_cast(c.rider_cost_per_order AS DOUBLE)) rider_cost,sum(7.0) packaging,
            CASE WHEN is_night THEN (SELECT 2300.0*enabled.n*night_count.n FROM enabled,night_count) ELSE 0 END store_cost
            FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
            WHERE o.since_launch GROUP BY 1,is_night)
          SELECT period,orders,gmv,discount,net_revenue,rider_cost,packaging,store_cost,
            net_revenue-rider_cost-packaging-store_cost margin,
            (net_revenue-rider_cost-packaging-store_cost)/orders margin_per_order
          FROM base ORDER BY period"""
        q6_result=con.execute(q6_sql).fetchall()
        print(f"\nQ6 SQL: {q6_sql}\nQ6 components and margin: {q6_result}")
        answers.append(("Q6 Contribution margin per order, night/day",str(q6_result),q6_sql))
        q6_sens_sql="""WITH bounds AS (SELECT date_diff('day',DATE '2026-09-28',max(CAST(created_ist_clean AS DATE)))+1 nights FROM orders_clean WHERE since_launch),
          enabled AS (SELECT count(*) n FROM raw_stores WHERE lower(trim(night_enabled))='true'),
          rev AS (SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END period,count(*) orders,
            sum(0.22*(gmv_num-discount_num)+delivery_fee_num) net_revenue,
            sum(try_cast(c.rider_cost_per_order AS DOUBLE)) rider,sum(7.0) packaging,
            CASE WHEN is_night THEN 2300.0*(SELECT n FROM enabled)*(SELECT nights FROM bounds) ELSE 0 END store_cost
            FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
            WHERE since_launch GROUP BY 1,is_night),
          refunds AS (SELECT CASE WHEN base_hour<4 THEN 'night' ELSE 'day' END period,
            sum(-gmv_num)*0.22 reversal FROM refunds_clean WHERE CAST(base_created_ist AS DATE)>=DATE '2026-09-28' GROUP BY 1)
          SELECT rev.period,(net_revenue-rider-packaging-store_cost)/orders headline_margin_per_order,
            (net_revenue-rider-packaging-store_cost-coalesce(reversal,0))/orders refund_reversal_sensitivity_per_order
          FROM rev LEFT JOIN refunds USING(period) ORDER BY rev.period"""
        q6_sensitivity=con.execute(q6_sens_sql).fetchall()
        print(f"\nQ6 sensitivity SQL: {q6_sens_sql}\nHeadline and refund-reversal margin per order: {q6_sensitivity}")
        answers.append(("Q6 labelled refund-reversal sensitivity including store cost",str(q6_sensitivity),q6_sens_sql))

        q7_sql="""WITH nights AS (SELECT count(DISTINCT CAST(created_ist_clean AS DATE)) n FROM orders_clean WHERE since_launch AND is_night),
          stores AS (SELECT city,count(*) FILTER(WHERE lower(trim(night_enabled))='true') enabled FROM raw_stores GROUP BY 1),
          city_margin AS (SELECT city_clean_final city,count(*) orders,sum(0.22*(gmv_num-discount_num)+delivery_fee_num) revenue,
            sum(try_cast(c.rider_cost_per_order AS DOUBLE)) rider,sum(7.0) packaging FROM orders_clean o
            JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
            WHERE since_launch AND is_night GROUP BY 1)
          SELECT m.city,m.orders,m.revenue,m.rider,m.packaging,2300.0*s.enabled*n.n store_cost,
            (m.revenue-m.rider-m.packaging-2300.0*s.enabled*n.n)/m.orders margin_per_night_order
          FROM city_margin m JOIN stores s USING(city) CROSS JOIN nights n ORDER BY margin_per_night_order"""
        q7_rows=con.execute(q7_sql).fetchall(); print(f"\nQ7 SQL: {q7_sql}\nQ7 full ranked city table: {q7_rows}")
        answers.append(("Q7 Contribution margin per night order by city, ranked",str(q7_rows),q7_sql))
        q8_sql="""WITH per_customer AS (SELECT customer_id,count(*) night_orders FROM orders_clean
          WHERE since_launch AND is_night GROUP BY 1)
          SELECT count(*) customers_with_night_order,count(*) FILTER(WHERE night_orders>=2) repeat_customers,
            count(*) FILTER(WHERE night_orders>=2)::DOUBLE/count(*)*100 repeat_rate_pct
          FROM per_customer"""
        q8_rows=con.execute(q8_sql).fetchall(); print(f"\nQ8 SQL: {q8_sql}\nQ8 counts and rate: {q8_rows}")
        answers.append(("Q8 Night repeat rate",str(q8_rows),q8_sql))

        null_sql="SELECT count(*) FROM orders_clean WHERE since_launch AND delivered_minutes_num IS NULL"
        print(f"\nDelivered-minute NULLs SQL: {null_sql}\nNULL count: {con.execute(null_sql).fetchone()[0]}\nOn-time rule: delivered_minutes <= promised_minutes.")

        # M2 margin build-up tables and CSVs by band, city x night/day, and night/day.
        margin_base="""SELECT o.*,CASE WHEN hour_clean<4 THEN '00-04' WHEN hour_clean<6 THEN '04-06'
          WHEN hour_clean<10 THEN '06-10' WHEN hour_clean<16 THEN '10-16' WHEN hour_clean<22 THEN '16-22' ELSE '22-24' END hour_band,
          0.22*(gmv_num-discount_num)+delivery_fee_num net_revenue,
          try_cast(c.rider_cost_per_order AS DOUBLE) rider_cost FROM orders_clean o
          JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean WHERE o.since_launch"""
        for label,group in [("hour_band","hour_band"),("city_night_day","city_clean_final,CASE WHEN is_night THEN 'night' ELSE 'day' END"),("night_day","CASE WHEN is_night THEN 'night' ELSE 'day' END")]:
          sql=f"""WITH b AS ({margin_base}),night_n AS (SELECT date_diff('day',DATE '2026-09-28',max(CAST(created_ist_clean AS DATE)))+1 n FROM orders_clean WHERE since_launch),
            enabled AS (SELECT city,count(*) FILTER(WHERE lower(trim(night_enabled))='true') n FROM raw_stores GROUP BY city),
            all_enabled AS (SELECT count(*) n FROM raw_stores WHERE lower(trim(night_enabled))='true'),
            agg AS (SELECT {group} AS segment,count(*) orders,sum(gmv_num) gmv,sum(discount_num) discount,sum(net_revenue) net_revenue,
              sum(rider_cost) rider_cost,sum(7.0) packaging,sum(CASE WHEN is_night THEN 1 ELSE 0 END) night_orders,
              min(city_clean_final) city_key FROM b GROUP BY {group}),
            costs AS (SELECT a.*,CASE WHEN a.night_orders>0 THEN 2300.0*
              CASE WHEN '{label}'='city_night_day' THEN coalesce(e.n,0) ELSE (SELECT n FROM all_enabled) END*
              (SELECT n FROM night_n) ELSE 0 END store_cost FROM agg a LEFT JOIN enabled e ON e.city=a.city_key)
            SELECT segment,orders,gmv,discount,net_revenue,rider_cost,packaging,store_cost,
              net_revenue-rider_cost-packaging-store_cost margin,
              (net_revenue-rider_cost-packaging-store_cost)/orders margin_per_order FROM costs"""
          if label=='hour_band':
            sql=f"""WITH calculated AS ({sql}),bands AS (SELECT * FROM (VALUES ('00-04'),('04-06'),('06-10'),('10-16'),('16-22'),('22-24')) v(segment))
              SELECT b.segment,coalesce(c.orders,0) orders,coalesce(c.gmv,0) gmv,coalesce(c.discount,0) discount,
                coalesce(c.net_revenue,0) net_revenue,coalesce(c.rider_cost,0) rider_cost,coalesce(c.packaging,0) packaging,
                coalesce(c.store_cost,0) store_cost,coalesce(c.margin,0) margin,coalesce(c.margin_per_order,0) margin_per_order
              FROM bands b LEFT JOIN calculated c USING(segment) ORDER BY b.segment"""
          if label=='city_night_day':
            sql=sql.replace('SELECT segment,orders,gmv', "SELECT city_key AS city,CASE WHEN night_orders>0 THEN 'night' ELSE 'day' END AS period,segment,orders,gmv")
          con.execute(f"COPY ({sql}) TO '{(ROOT/(label+'.csv')).as_posix()}' (HEADER, DELIMITER ',')")
          query('M2 '+label,sql,100)
          if label=='city_night_day':
            city_cost_total=con.execute("SELECT sum(store_cost) FROM ("+sql+") WHERE period='night'").fetchone()[0]
            q6_night_margin=next((row[8] for row in q6_result if row[0]=='night'),None)
            city_night_margin=con.execute("SELECT sum(margin) FROM ("+sql+") WHERE period='night'").fetchone()[0]
            total_night_cost=con.execute("SELECT 2300.0*(SELECT count(*) FROM raw_stores WHERE lower(trim(night_enabled))='true')*(SELECT date_diff('day',DATE '2026-09-28',max(CAST(created_ist_clean AS DATE)))+1 FROM orders_clean WHERE since_launch)").fetchone()[0]
            assert abs(city_cost_total-total_night_cost)<0.01, f'City night store costs {city_cost_total} do not sum to total {total_night_cost}'
            assert abs(city_night_margin-q6_night_margin)<0.01, f'City night margins {city_night_margin} do not sum to Q6 night margin {q6_night_margin}'
            print(f"Assertions passed: city night store costs={city_cost_total}; total={total_night_cost}; city night margins={city_night_margin}; Q6 night margin={q6_night_margin}")
          if label in ('hour_band','night_day'):
            target='00-04' if label=='hour_band' else 'night'
            row=con.execute(f"SELECT store_cost,margin,margin_per_order FROM ({sql}) WHERE segment='{target}'").fetchone()
            q6row=next((r for r in q6_result if r[0]=='night'),None)
            assert q6row is not None and all(abs(float(row[i])-float(q6row[j]))<0.01 for i,j in enumerate((7,8,9))), f'{label} {target} does not match Q6 night row: {row} vs {q6row[7:10]}'
            print(f"Assertion passed: {label} {target} store cost, margin and per-order margin match Q6 night row")

        with (ROOT/'answers.md').open('w',encoding='utf-8') as f:
          f.write('# Requested answers\n\n| question | answer | query |\n|---|---|---|\n')
          for q,a,sql in answers:
            f.write('| '+q.replace('|','\\|')+' | '+a.replace('|','\\|')+' | `'+sql.replace('`','\\`').replace('\n',' ')+'` |\n')
        print("Wrote answers.md")

        # M1 before/after counts are direct counts from DuckDB stages.
        m1=[
          ('Timestamp normalization',table_count('raw_orders'),'Create created_ist; no rows removed',table_count('raw_orders'),table_count('orders_typed')),
          ('City mapping',count_rows('SELECT count(*) FROM orders_city WHERE city_clean IS NULL'),'Trim/lower/map requested aliases; unmapped rows remain NULL',table_count('orders_typed'),table_count('orders_city')),
          ('Duplicate order IDs',table_count('orders_city')-table_count('orders_dedup'),'Keep app copy for duplicate IDs; -R IDs remain distinct',table_count('orders_city'),table_count('orders_dedup')),
          ('Test orders',table_count('orders_dedup')-table_count('orders_dedup_not_test'),'Remove is_test and C_TEST_QA rows',table_count('orders_dedup'),table_count('orders_dedup_not_test')),
          ('Delivered non-test orders',table_count('orders_dedup_not_test')-table_count('orders_clean'),'Keep delivered rows in orders_clean',table_count('orders_dedup_not_test'),table_count('orders_clean')),
          ('Refund rows',table_count('refunds_linked'),'Keep -R rows separate and attach base order attributes',table_count('refunds_linked'),table_count('refunds_clean')),
        ]
        with M1_PATH.open('w',encoding='utf-8') as md:
          md.write('# M1 data quality steps\n\n| issue | rows affected | fix | count before | count after |\n|---|---:|---|---:|---:|\n')
          for row in m1: md.write('| '+' | '.join(str(v).replace('|','\\|') for v in row)+' |\n')
        print(f"\nWrote {M1_PATH.name}")

        q1_sql="SELECT count(*) AS delivered_orders_after_cleaning FROM orders_clean"
        q10_sql="SELECT count(*)-count(DISTINCT order_id) AS duplicate_order_rows_removed FROM orders_city"
        q11_sql="SELECT count(*) AS raw_utc_stamped_rows FROM raw_orders WHERE regexp_matches(created_at,'[zZ]$|[+]00:00$')"
        for label,sql in [('Q1',q1_sql),('Q10',q10_sql),('Q11',q11_sql)]:
          print(f"\n{label} SQL: {sql}")
          print(f"{label} result: {con.execute(sql).fetchone()[0]}")
        con.close()
        print("DONE")



