> Early exploration notes. The final cleaning rules are in `m1_table.md`.

# Exploration findings

This is an exploration record only. No source data was cleaned, and none of the 12 business questions was answered.

## Run and file profiles

The latest `exploration_run.txt` completed under DuckDB 2.0.1. The script loaded CSV columns as `VARCHAR`, preserving raw strings. File counts and key candidates from the run:

| File | Rows | Observed columns / likely key | Date range in run |
|---|---:|---|---|
| `orders.csv` | 340,249 | 15 columns; `order_id` repeats | `created_at` wall-clock parse: 2026-08-03 00:30:34 to 2026-11-23 04:33:26; 0 unparseable |
| `customers.csv` | 42,000 | `customer_id`, `city`, `signup_date`; candidate key `customer_id` | 2025-06-30 to 2026-08-03; 0 unparseable |
| `stores.csv` | 28 | `store_id`, `city`, `night_enabled`; candidate key `store_id` | — |
| `riders.csv` | 240 | `rider_id`, `city`; candidate key `rider_id` | — |
| `experiment_assignment.csv` | 42,000 | `customer_id`, `experiment_group`, `assigned_at`; candidate key `customer_id` | 2026-09-28 only; 0 unparseable |
| `cost_rider_by_hour.csv` | 24 | `hour`, `rider_cost_per_order`; candidate key `hour` | — |
| `cost_sheet.json` | JSON object | Scalar assumptions, no row key | — |

The order date range is a parsed wall-clock range, not a normalized IST range. Raw schema types are all VARCHAR by design; typed conversion should happen in separate analysis expressions. Expected joins: orders.customer_id→customers.customer_id and experiment_assignment.customer_id; orders.store_id→stores.store_id; orders.rider_id→riders.rider_id; local order hour→cost_rider_by_hour.hour.

No duplicate keys were found in customers, stores, riders, or assignment (0 affected groups for each). Status counts were DELIVERED 321,328; REFUNDED 10,128; CANCELLED 8,793.

## Issues measured, with examples and suggested handling

### Duplicate order IDs

The run measured **3,702 affected order IDs**, **7,404 rows in those groups**, and **3,702 extra rows** if one row per ID were eventually retained. Each displayed group had 2 rows. The difference query found **4,888 order_id/column pairs** with distinct values among copies, so these are not all identical full-row copies. It must not be assumed that every extra row can be dropped without a survivor rule.

Examples:

1. `O0000129`: same GMV/discount/fee in the displayed copies, but city is `Mumbai` vs `mumbai`; timestamp is `2026-08-03 07:09:24` vs `2026-08-03T01:39:24Z`; source is `app` vs `legacy_pos`.
2. `O0000131`: duplicate group of 2; the displayed group summary flags 0 test rows and 0 refund/negative rows.
3. `O0323902-R`: shown in the run among duplicate groups, 2 rows, both flagged refund/negative.

The duplicate row listing also showed duplicate test IDs, for example `T0007163`, `T0017564`, and `T0024946`, each with 2 rows and 2 test rows. The run does not provide an aggregate number of duplicate groups/rows overlapping tests and refunds. Proposed handling: report these overlaps separately and do not remove conflicting copies until an authoritative tie-break rule is established.

### City spelling variants

Exact labels and counts from the four city-bearing tables:

| Table | Raw city spelling | Rows |
|---|---|---:|
| orders | Bengaluru | 80,300 |
| orders | Mumbai | 72,839 |
| orders | Gurugram | 42,640 |
| orders | Hyderabad | 42,111 |
| orders | Bombay | 15,687 |
| orders | mumbai | 15,577 |
| orders | `bengaluru ` (trailing space) | 11,624 |
| orders | Bangalore | 11,578 |
| orders | BLR | 11,501 |
| orders | Gurgaon | 9,228 |
| orders | gurugram | 9,088 |
| orders | `hyderabad ` (trailing space) | 9,041 |
| orders | Hyd | 9,035 |
| customers | Bengaluru | 14,374 |
| customers | Mumbai | 12,641 |
| customers | Gurugram | 7,527 |
| customers | Hyderabad | 7,458 |
| stores | Bengaluru / Gurugram / Hyderabad / Mumbai | 7 each |
| riders | Bengaluru / Gurugram / Hyderabad / Mumbai | 60 each |

There are 13 distinct order labels and 4 in each dimension table. Three examples of noncanonical order labels are `Bombay` (15,687), `BLR` (11,501), and `bengaluru ` (11,624). Proposed handling: use a reviewed mapping to dimension city names and retain the original string for audit. The exact count of orders with noncanonical labels is 102,359, computed as total orders minus the four canonical spelling counts (340,249 − 237,890); this is a spelling-row count, not a count of unique orders after deduplication.

### Mixed timestamp formats and timezone evidence

Raw timestamp format counts by `source_system`:

| Source | Format | Rows | Range/examples from run |
|---|---|---:|---|
| app | no offset | 238,025 | first `2026-08-03 06:00:31`; last `2026-11-23 04:33:26` |
| legacy_pos | `Z` | 102,224 | first `2026-08-03T00:30:34Z`; last `2026-11-22T23:33:47Z` |

No `+00:00`, `+05:30`, or other offset format appeared in the format aggregation. Three timestamp examples per bucket:

- no-offset app: `2026-08-04 12:33:32` (O0000001), `2026-08-04 20:34:40` (O0000000), `2026-08-06 17:21:27` (O0000003).
- Z legacy_pos: `2026-08-03T10:35:46Z` (O0000007), `2026-08-03T13:32:02Z` (O0000006), `2026-08-05T14:43:11Z` (O0000002).

`Z` explicitly identifies UTC. The no-offset spelling alone is timezone-ambiguous. There is stronger pair-level evidence in duplicate `O0000129`: the app wall time `07:09:24` and legacy `01:39:24Z` represent the same instant if the app value is IST (UTC+05:30), and all other displayed business fields match. This supports, but does not by itself prove for all app rows, the hypothesis that app timestamps are IST and legacy_pos timestamps are UTC. The README says timezone mix is associated with `source_system`, but does not explicitly map source to zone. Proposed handling: verify this 5:30 relationship across many cross-source duplicate pairs, then document the mapping and convert to IST; until that validation, classify app no-offset values as ambiguous.

### Refunds stored as negative rows

The refund/negative-money check returned **10,128 rows**, matching the 10,128 REFUNDED status rows. Three examples:

1. `O0306630-R`: REFUNDED, GMV `-369.65`, delivery fee `0.0`.
2. `O0191471-R`: REFUNDED, GMV `-348.86`, delivery fee `0.0`.
3. `O0161157-R`: REFUNDED, GMV `-545.61`, delivery fee `0.0`.

Proposed handling: preserve these as negative refund events and link to the original order using the documented linkage convention. The data example IDs carry an `-R` suffix; validate the exact base-ID linkage before aggregation. Do not treat a refund row as a delivered order.

### Test orders

**917** rows had `is_test=True`. Three examples:

1. `T0255645`, customer `C_TEST_QA`, GMV `1.0`, status DELIVERED.
2. `T0097453`, customer `C_TEST_QA`, city `Bombay`, GMV `1.0`, status DELIVERED.
3. `T0284164`, customer `C_TEST_QA`, city `Bombay`, GMV `1.0`, status DELIVERED.

Proposed handling: exclude explicit test-flag rows from business metrics after preserving a raw audit count. All 917 unmatched customer/assignment rows shown by the run use test customer `C_TEST_QA`; this is consistent with test rows being outside the customer and experiment dimensions.

### Nulls and impossible values

The selected required-field null/blank check found **0 affected order rows**. Three examples are therefore not applicable. `promo_code` and `delivered_minutes` can be null in ordinary non-delivery/refund cases, so they should not be treated as universal required fields without status-aware rules.

The broad numeric-impossibility check returned **10,299 rows**; the displayed examples are negative refund rows (`O0306630-R`, `O0191471-R`, `O0161157-R`). Since 10,128 are refund rows, the query includes at least 171 additional rows; the output does not break down the predicate causing those rows. The check also marks all negative GMV as “impossible,” which is inappropriate for documented refund rows. Proposed handling: separate expected negative refund amounts from truly invalid values, then rerun status-aware range checks. Three examples of the measured broad-check issue are the three refund IDs above; the 171 other rows need a targeted follow-up before calling them impossible.

### Unmatched and missing keys

The orders-to-customer/store/rider left-join check returned **917 rows**. The orders-to-experiment-assignment check also returned **917 rows**. Examples:

1. `T0007499`, customer `C_TEST_QA`, store `SHYD02`, rider `RHYD043`.
2. `T0131366`, customer `C_TEST_QA`, store `SBEN00`, rider `RBEN023`.
3. `T0049949`, customer `C_TEST_QA`, store `SHYD05`, rider `RHYD043`.

The examples have valid-looking store/rider IDs but the shared test customer is absent from customer and assignment dimensions. The current unmatched-foreign-key query combines all three dimensions, so its 917 count is rows with at least one unmatched key, not per-dimension counts. Proposed handling: inspect per-key counts separately; do not impute these test customers into the experiment.

### Other measured checks

- Duplicate customer/store/rider/assignment keys: 0 groups (3 examples not applicable).
- Status values: DELIVERED 321,328; REFUNDED 10,128; CANCELLED 8,793. Examples of each status are given above for refunded/test; a delivered example is `O0000129`, and a cancelled example is not shown in the run. The status aggregation itself is a profile, not an issue.
- Timestamp parse failures: 0 for orders, customers, and assignment dates.
- Source values: app 238,025 and legacy_pos 102,224.

## Definitions, with source wording

### Settled by the files

- **Night/day boundary:** `questions.md`: “Night = orders placed between 00:00 and 04:00 IST. Everything else is day.” `brief.md` says “Night = orders placed 00:00 to 04:00 IST; everything else is day.”
- **Launch start:** `questions.md`: “Since launch = orders placed on or after 28 September 2026, 00:00 IST (night delivery launched in week 9).” `brief.md` says “Since launch = orders on or after 28 September 2026, 00:00 IST.”
- **Metric population:** `questions.md`: “Answer on cleaned data: delivered orders only, duplicates, test orders and city spellings fixed, timestamps in IST. Refunds are separate negative rows linked by `order_id`.” So order metrics use delivered orders after the named cleaning steps, while refunds remain separately linked negative rows.
- **Net GMV:** question 2 says “net GMV (GMV minus refunds) by city since launch.” This defines net GMV conceptually. The measured refund rows have negative GMV; ensure not to subtract a negative value twice.
- **Net revenue formula:** `cost_sheet.json` note: “Net revenue = 22% of (GMV - discount) + delivery fee.” Thus subtract discount before multiplying by 22%, then add delivery fee. The file provides `gross_margin_on_goods: 0.22` and `packaging_cost_per_order: 7.0`.
- **Night store cost eligibility:** `cost_sheet.json` note: “Night store cost applies to night-enabled stores for every night (00:00-04:00 IST) since launch, spread over that store-night's orders.” Thus only enabled stores incur the listed INR 2,300 per store-night, spread over orders in that store-night where there are orders.
- **Experiment denominator/grouping:** question 12 says “night orders per assigned user” and `experiment_assignment.csv` contains one row per customer in this run; all assignment dates are 2026-09-28 and there are 0 duplicate assignment keys. `brief.md` says delivery was waived “for a random half of users.” This supports assigned-user grouping and assignment-based analysis. All observed unmatched assignment rows are test rows.
- **Refund records:** README says “refunds (negative rows, status REFUNDED)”; questions says “Refunds are separate negative rows linked by `order_id`.” These are separate adjustments, not extra delivered orders.

### Only unresolved decisions

1. **Zero-order store-nights:** `brief.md` explicitly asks for contribution margin “including store-nights with no orders,” while the cost sheet says to spread each enabled store-night cost “over that store-night's orders.” A zero-order night has no orders to spread over. Should those costs be shown as unallocated total cost, or should a broader per-order denominator/period allocation be used? The files do not specify this. The end date for the set of nights also is not explicitly stated.
2. **Refund effect on contribution margin:** The formula defines net revenue from GMV, discount and delivery fee; net GMV explicitly subtracts refunds. The files do not say whether contribution margin should reverse goods margin on refunded GMV and/or reverse delivery-fee revenue. Please specify if this is needed for the later margin question.
3. **Observed orders at disabled stores:** Cost applies to night-enabled stores only, but the files do not say whether night orders found at a store marked disabled should remain in night order metrics and be flagged or be excluded. Resolve after profiling those rows.
4. **Conflicting duplicate copies:** 4,888 differing order_id/column pairs show conflicts exist. The files say duplicates should be fixed/removed but provide no survivor rule when timestamps/source/city differ. A verified UTC→IST normalization may show some timestamp differences are equivalent instants, but it does not resolve every potential field difference. Keep all source copies until a principled tie-break rule is chosen.

No other definition question remains open from the brief, README, questions, and cost sheet. The experiment file’s measured uniqueness/date facts resolve the assignment multiplicity/timing concerns for the current data.
