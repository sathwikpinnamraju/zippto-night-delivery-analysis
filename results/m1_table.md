# M1 data quality steps

| issue | rows affected | fix | count before | count after |
|---|---:|---|---:|---:|
| Duplicate order IDs | 3,702 extra rows; duplicate groups: 17 test, 123 refund, 3,562 normal; 1,547 cross-source and 2,155 same-source groups | Cross-source duplicates: keep the app copy (copies are identical after timezone and city normalisation, differing only in source_system). Same-source duplicates: keep one, since the copies are identical. | 340,249 | 336,547 |
| City spellings | 102,359 rows had a non-canonical spelling; 0 unmapped after mapping | Trim and lowercase, then map aliases to the four canonical cities | 340,249 rows | 340,249 rows; 0 unmapped |
| UTC timestamps | 102,224 UTC-stamped rows converted; 1,547 cross-source duplicate pairs agree at 0 minutes after conversion | Convert UTC timestamps to IST; preserve no-offset timestamps as IST | 340,249 rows | 340,249 rows |
| Test orders | 900 | Remove rows marked `is_test` or customer `C_TEST_QA` | 336,547 | 335,647 |
| Cancelled orders | 8,661 | Exclude cancelled rows from the delivered-order output; retain them in source stages for counting | 335,647 | 326,986 |
| Refund rows separated from the order set | 10,005 | kept in refunds_clean and linked to base orders; not counted as delivered orders | 326,986 | 316,981 |
| Refund rows linked to base orders | 10,005 refund rows after dedupe; all linked at exactly +6 hours | Keep each `-R` ID separate and attribute the base order's IST timestamp, hour and city | 10,005 | 10,005 |
| Final delivered orders | - | Keep delivered, deduped, non-test orders in `orders_clean` | 326,986 | 316,981 |

Counts above were queried from `clean.duckdb`: raw/stage table counts, duplicate groups, raw city values, raw timestamp strings, refund links, and final statuses. The normal duplicate groups are the remaining groups after the test and refund classifications.

## Checked and clean

- GMV outliers and invalid delivered/promised-minute values: 0 rows.
- Discounts below zero or greater than GMV: 0 rows.
- Store/rider/customer city mismatches and orders before signup: 0 rows.
- Promo/discount attribution mismatches: 0 rows.
- Order ID format anomalies, refunds larger than base GMV, unexpected statuses, and out-of-range timestamps: 0 rows.
- Delivery fees follow the expected groups: day ₹15, control night ₹25, free-delivery night ₹0.
- Promises are 10 minutes for day and 15 minutes for night; on-time rates are 66.58% day and 80.31% night.
