from pathlib import Path
import json
import duckdb

ROOT = Path(__file__).resolve().parent
CSV_FILES = {
    "orders": "orders.csv", "customers": "customers.csv", "stores": "stores.csv",
    "riders": "riders.csv", "experiment_assignment": "experiment_assignment.csv",
    "cost_rider_by_hour": "cost_rider_by_hour.csv",
}
con = duckdb.connect()
for table, filename in CSV_FILES.items():
    path = str(ROOT / filename).replace("'", "''")
    # all_varchar keeps the source exactly as text, especially created_at.
    con.execute(f"CREATE VIEW raw_{table} AS SELECT * FROM read_csv('{path}', header=true, all_varchar=true)")


def show(title, sql, examples=3):
    print(f"\n### {title}")
    result = con.execute(sql)
    columns = [x[0] for x in result.description]
    rows = result.fetchall()
    print("affected rows/groups:", len(rows))
    print("columns:", columns)
    for row in rows[:min(examples, 3)]:
        print(dict(zip(columns, row)))
    if not rows:
        print("(none)")
    return rows

print("DuckDB", duckdb.__version__)
print("ROOT", ROOT)

# Per-file row count, raw types, sample, date ranges, and key checks.
for table, filename in CSV_FILES.items():
    print(f"\n## FILE {filename}")
    print("raw columns/types:", con.execute(f"DESCRIBE raw_{table}").fetchall())
    print("row count:", con.execute(f"SELECT count(*) FROM raw_{table}").fetchone()[0])
    print("first 3 rows:")
    for r in con.execute(f"SELECT * FROM raw_{table} LIMIT 3").fetchall():
        print(r)
    datecol = {"orders":"created_at", "customers":"signup_date", "experiment_assignment":"assigned_at"}.get(table)
    if datecol:
        show(f"{table} parsed date range (raw retained)", f"SELECT min(try_cast({datecol} AS TIMESTAMP)) min_value, max(try_cast({datecol} AS TIMESTAMP)) max_value, count(*) FILTER (WHERE try_cast({datecol} AS TIMESTAMP) IS NULL AND nullif(trim({datecol}), '') IS NOT NULL) unparseable FROM raw_{table}", 1)

print("\n## COST SHEET")
print(json.loads((ROOT / "cost_sheet.json").read_text(encoding="utf-8-sig")))

# Report all distinct city labels, not normalized, for each city-bearing table.
for table in ("orders", "customers", "stores", "riders"):
    if "city" in [r[0] for r in con.execute(f"DESCRIBE raw_{table}").fetchall()]:
        show(f"all distinct city spellings: {table}", f"SELECT city, count(*) AS row_count FROM raw_{table} GROUP BY city ORDER BY row_count DESC, city", 1000)

# Timestamp spelling buckets. Z and offsets are preserved exactly; all remaining strings are no-offset.
show("timestamp formats by source_system", """
SELECT source_system,
 CASE WHEN regexp_matches(created_at, '(?i)z$') THEN 'Z'
      WHEN regexp_matches(created_at, '[+]00:00$') THEN '+00:00'
      WHEN regexp_matches(created_at, '[+]05:30$') THEN '+05:30'
      WHEN regexp_matches(created_at, '([+-][0-9]{2}:[0-9]{2})$') THEN 'other offset'
      ELSE 'no offset' END AS format,
 count(*) AS row_count,
 min(created_at) AS first_example,
 max(created_at) AS last_example
FROM raw_orders GROUP BY source_system, format ORDER BY source_system, format
""", 100)
show("timestamp format example rows", """
SELECT source_system, created_at, order_id, status, city, gmv
FROM raw_orders
QUALIFY row_number() OVER (PARTITION BY source_system,
 CASE WHEN regexp_matches(created_at, '(?i)z$') THEN 'Z'
      WHEN regexp_matches(created_at, '[+]00:00$') THEN '+00:00'
      WHEN regexp_matches(created_at, '[+]05:30$') THEN '+05:30'
      WHEN regexp_matches(created_at, '([+-][0-9]{2}:[0-9]{2})$') THEN 'other offset'
      ELSE 'no offset' END ORDER BY order_id) <= 3
ORDER BY source_system, created_at
""", 100)

# Duplicate order_id groups and exact differences across all source columns.
show("duplicate order_id summary (groups, rows, extras)", """
WITH g AS (SELECT order_id, count(*) n FROM raw_orders GROUP BY order_id HAVING count(*) > 1)
SELECT count(*) AS affected_order_ids, sum(n) AS rows_in_duplicate_groups,
       sum(n - 1) AS extra_rows_to_remove FROM g
""", 1)
show("duplicate order_id groups with row counts", """
SELECT order_id, count(*) AS rows_in_group,
       count(*) FILTER (WHERE try_cast(is_test AS BOOLEAN)) AS test_rows,
       count(*) FILTER (WHERE upper(status) LIKE '%REFUND%' OR try_cast(gmv AS DOUBLE) < 0 OR try_cast(discount AS DOUBLE) < 0 OR try_cast(delivery_fee AS DOUBLE) < 0) AS refund_or_negative_rows
FROM raw_orders GROUP BY order_id HAVING count(*) > 1 ORDER BY rows_in_group DESC, order_id
""", 1000000)
show("columns that differ among copies of duplicate order_ids", """
WITH d AS (SELECT order_id FROM raw_orders GROUP BY order_id HAVING count(*) > 1),
long AS (
  SELECT order_id, column_name, val
  FROM raw_orders UNPIVOT (val FOR column_name IN
    (customer_id, store_id, rider_id, city, created_at, source_system, status, gmv, discount, delivery_fee, promo_code, promised_minutes, delivered_minutes, is_test))
  WHERE order_id IN (SELECT order_id FROM d)
)
SELECT order_id, column_name, count(DISTINCT val) AS distinct_values,
       string_agg(DISTINCT coalesce(val,'<NULL>'), ' || ') AS values_seen
FROM long GROUP BY order_id, column_name HAVING count(DISTINCT val) > 1 ORDER BY order_id, column_name
""", 3)
show("duplicate rows overlapping refund/test flags", """
WITH d AS (SELECT order_id FROM raw_orders GROUP BY order_id HAVING count(*) > 1)
SELECT order_id, created_at, status, gmv, discount, delivery_fee, is_test,
       (upper(status) LIKE '%REFUND%' OR try_cast(gmv AS DOUBLE)<0 OR try_cast(discount AS DOUBLE)<0 OR try_cast(delivery_fee AS DOUBLE)<0) AS refund_or_negative,
       try_cast(is_test AS BOOLEAN) AS test_flag
FROM raw_orders JOIN d USING(order_id) ORDER BY order_id, created_at
""", 3)

# Other checks. These return the full affected rows (first 3 printed).
show("refund or negative monetary rows", "SELECT * FROM raw_orders WHERE upper(status) LIKE '%REFUND%' OR try_cast(gmv AS DOUBLE)<0 OR try_cast(discount AS DOUBLE)<0 OR try_cast(delivery_fee AS DOUBLE)<0")
show("test rows", "SELECT * FROM raw_orders WHERE try_cast(is_test AS BOOLEAN) = TRUE")
show("null or blank order fields", "SELECT * FROM raw_orders WHERE order_id IS NULL OR trim(order_id)='' OR customer_id IS NULL OR trim(customer_id)='' OR store_id IS NULL OR trim(store_id)='' OR rider_id IS NULL OR trim(rider_id)='' OR city IS NULL OR trim(city)='' OR created_at IS NULL OR trim(created_at)='' OR try_cast(gmv AS DOUBLE) IS NULL OR try_cast(discount AS DOUBLE) IS NULL OR try_cast(delivery_fee AS DOUBLE) IS NULL")
show("impossible numeric values", "SELECT * FROM raw_orders WHERE try_cast(gmv AS DOUBLE)<0 OR try_cast(discount AS DOUBLE)<0 OR try_cast(delivery_fee AS DOUBLE)<0 OR try_cast(promised_minutes AS DOUBLE)<=0 OR try_cast(delivered_minutes AS DOUBLE)<0 OR try_cast(discount AS DOUBLE)>try_cast(gmv AS DOUBLE)")
show("unmatched foreign keys", "SELECT o.* FROM raw_orders o LEFT JOIN raw_customers c ON o.customer_id=c.customer_id LEFT JOIN raw_stores s ON o.store_id=s.store_id LEFT JOIN raw_riders r ON o.rider_id=r.rider_id WHERE c.customer_id IS NULL OR s.store_id IS NULL OR r.rider_id IS NULL")
show("orders missing experiment assignment", "SELECT o.* FROM raw_orders o LEFT JOIN raw_experiment_assignment a ON o.customer_id=a.customer_id WHERE a.customer_id IS NULL")
show("duplicate dimension/assignment keys", """
SELECT entity, key, n FROM (
 SELECT 'customer' entity, customer_id key, count(*) n FROM raw_customers GROUP BY customer_id HAVING count(*)>1
 UNION ALL SELECT 'store', store_id, count(*) FROM raw_stores GROUP BY store_id HAVING count(*)>1
 UNION ALL SELECT 'rider', rider_id, count(*) FROM raw_riders GROUP BY rider_id HAVING count(*)>1
 UNION ALL SELECT 'assignment customer', customer_id, count(*) FROM raw_experiment_assignment GROUP BY customer_id HAVING count(*)>1
) ORDER BY entity,key
""", 3)
show("status values", "SELECT status, count(*) AS row_count FROM raw_orders GROUP BY status ORDER BY row_count DESC")
show("source_system values", "SELECT source_system, count(*) AS row_count FROM raw_orders GROUP BY source_system ORDER BY row_count DESC")

# Evidence for naive timestamps: compare source, formats, and adjacent event markers without assigning timezone.
show("naive timestamp evidence by source and status", """
SELECT source_system, status, count(*) row_count,
 min(try_cast(created_at AS TIMESTAMP)) min_wall_clock,
 max(try_cast(created_at AS TIMESTAMP)) max_wall_clock,
 count(*) FILTER (WHERE try_cast(delivered_minutes AS DOUBLE) IS NOT NULL) rows_with_delivery_duration
FROM raw_orders WHERE NOT regexp_matches(created_at, '([zZ]|[+-][0-9]{2}:[0-9]{2})$')
GROUP BY source_system,status ORDER BY source_system,status
""", 100)
print("\nExploration completed. No cleaned table or answer to the 12 questions is produced.")
