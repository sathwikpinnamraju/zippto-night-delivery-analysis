# Additional data-quality sweep

## GMV profile

Min=53.51, max=4088.4, p0.1=126.15, p1=177.33, p99=1472.3957999999964, p99.9=2084.986620000009.

## GMV outliers

- Rows affected/groups: **0**
- Suggested fix: Review source transactions; correct confirmed entry errors and retain legitimate high-value orders.

## Delivered rows: delivered_minutes_num zero

- Rows affected/groups: **0**
- Suggested fix: Validate source duration and units; repair from delivery event records or mark invalid.

## Delivered rows: delivered_minutes_num negative

- Rows affected/groups: **0**
- Suggested fix: Validate source duration and units; repair from delivery event records or mark invalid.

## Delivered rows: delivered_minutes_num null

- Rows affected/groups: **0**
- Suggested fix: Validate source duration and units; repair from delivery event records or mark invalid.

## Delivered rows: delivered_minutes_num above 120

- Rows affected/groups: **0**
- Suggested fix: Validate source duration and units; repair from delivery event records or mark invalid.

## Delivered rows: promised_minutes_num zero

- Rows affected/groups: **0**
- Suggested fix: Validate source duration and units; repair from delivery event records or mark invalid.

## Delivered rows: promised_minutes_num negative

- Rows affected/groups: **0**
- Suggested fix: Validate source duration and units; repair from delivery event records or mark invalid.

## Delivered rows: promised_minutes_num null

- Rows affected/groups: **0**
- Suggested fix: Validate source duration and units; repair from delivery event records or mark invalid.

## Delivered rows: promised_minutes_num above 120

- Rows affected/groups: **0**
- Suggested fix: Validate source duration and units; repair from delivery event records or mark invalid.

## Promised minutes distribution

- Rows affected/groups: **2**
- Suggested fix: Inspect unusual promise bands against product rules.

Examples:

```text
 promised_minutes_num   rows
                 10.0 290769
                 15.0  29673
```

## Discount greater than GMV on non-refund rows

- Rows affected/groups: **0**
- Suggested fix: Check promotion calculation and currency units; change only with source evidence.

## Negative discounts

- Rows affected/groups: **0**
- Suggested fix: Check whether values are reversals; model confirmed reversals separately.

## Delivery fee values since launch

| period | experiment_group | delivery_fee | rows |
| --- | --- | --- | --- |
| day | control | 15.0 | 71512 |
| day | free_delivery | 15.0 | 72871 |
| night | control | 25.0 | 13589 |
| night | free_delivery | 0.0 | 15754 |

- Suggested fix: compare against period and experiment fee policy; retain valid pricing.
## Promised minutes by city and night/day

| period | city | promised_minutes_num | rows |
| --- | --- | --- | --- |
| day | Bengaluru | 10.0 | 48679 |
| day | Gurugram | 10.0 | 25770 |
| day | Hyderabad | 10.0 | 25581 |
| day | Mumbai | 10.0 | 44353 |
| night | Bengaluru | 15.0 | 10070 |
| night | Gurugram | 15.0 | 5239 |
| night | Hyderabad | 15.0 | 5061 |
| night | Mumbai | 15.0 | 8973 |

## On-time by night/day and promised minutes

| period | promised_minutes_num | rows | ontime | ontime_pct |
| --- | --- | --- | --- | --- |
| day | 10.0 | 144383 | 96136 | 66.58401612378188 |
| night | 15.0 | 29343 | 23566 | 80.31216985311659 |

Compare on-time rates within each promise band before attributing an aggregate night/day difference to promise length.

## Store city vs mapped order city

- Rows affected/groups: **0**
- Suggested fix: Validate store master city and canonical mapping; preserve raw values for audit.

## Rider city vs mapped order city

- Rows affected/groups: **0**
- Suggested fix: Validate rider assignment and canonical city mapping.

## Order before customer signup

- Rows affected/groups: **0**
- Suggested fix: Check timezone interpretation and signup source against authoritative records.

## Customer city vs order city

- Rows affected/groups: **0**
- Suggested fix: Confirm whether customer city is home/signup city or delivery city before treating this as an error.

## Promo missing with positive discount

- Rows affected/groups: **0**
- Suggested fix: Recover promo attribution from events if available; otherwise retain discount and mark attribution missing.

## Promo set with zero discount

- Rows affected/groups: **0**
- Suggested fix: Check whether code was valid, informational, or rejected.

## Distinct promo_code values

| promo_code | rows |
| --- | --- |
| None | 280153 |
| SAVE15 | 53565 |
| NIGHT15 | 5614 |

## Order ID format anomalies

- Rows affected/groups: **0**
- Suggested fix: Validate identifier generation; preserve raw IDs and map confirmed aliases only.

## Refund exceeds base GMV

- Rows affected/groups: **0**
- Suggested fix: Validate refund/base linkage and amount semantics; inspect full or partial refund policy.

## Unexpected statuses

- Rows affected/groups: **0**
- Suggested fix: Define new status meanings before mapping them; retain source status.

## Timestamps outside expected IST range

- Rows affected/groups: **0**
- Suggested fix: Check source timezone conversion and extract boundaries against source evidence.

## Cancelled orders night/day since launch

- Rows affected/groups: **2**
- Suggested fix: This is a descriptive split; exclude cancelled orders from delivered-order metrics.

Examples:

```text
period  rows
   day  3734
 night  1262
```

