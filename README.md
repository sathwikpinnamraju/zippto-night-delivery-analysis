# Zippto Night Owl: is midnight grocery delivery worth it?

Solo data analytics project by Sathwik, using Python, SQL (DuckDB) and Streamlit.

Zippto, a 10-minute grocery delivery app, launched midnight-to-4 AM delivery in four cities on 28 Sep 2026 and waived the delivery fee for a random half of users. The CFO says nights burn cash; Growth says they build a habit. This repo settles it with data.

**Decision:** do not roll out free delivery; pause night in Hyderabad and Gurugram; keep Bengaluru and Mumbai as a time-boxed test aiming for about 47 orders per store-night.

| Deliverable | Where |
|---|---|
| Report with CFO memo (page 1) | [REPORT.pdf](REPORT.pdf) |
| Live dashboard:               | https://zippto-grocery-app.streamlit.app/   |
| 12 answers with queries | `answers.md`, `queries.sql` |
| Data quality (M1) | `results/m1_table.md`, `results/data_issues.md`, `results/sweep.md` |
| Unit economics (M2) | `results/breakeven.md`, `results/hour_band.csv`, `results/night_day.csv`, `results/city_night_day.csv` |
| Experiment (M4) | `results/experiment_part1.md`, `part2`, `part3` |
| Forecast (bonus) | `results/forecast.md` |

## Key results (since launch, 28 Sep to 22 Nov 2026)

- 316,981 delivered orders after cleaning (3,702 duplicate rows removed; 102,224 raw rows had UTC timestamps).
- Margin per order: night -₹21.52, day +₹97.17. A night order earns ₹48.71 before the fixed store cost; a store-night needs about 47 orders and averages 32.7.
- Free delivery: night orders per assigned user +14.9%, fading from +36.6% in week 1 to about 0% in week 8; margin -₹12.48 per assigned user.
- Pausing Hyderabad and Gurugram nights: +₹5.29 lakh over 56 nights (what-if; assumes no orders move).

## How to reproduce

1. Download the dataset (https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797833337810-zippto_night_owl_v1.1.zip) and put `orders.csv`, `customers.csv`, `stores.csv`, `riders.csv`, `experiment_assignment.csv`, `questions.md`, `cost_rider_by_hour.csv` and `cost_sheet.json` in the repo root (they are git-ignored).
2. `pip install -r requirements-analysis.txt`
3. Run the scripts in order. Each writes its outputs next to itself; the copies in `results/` are from my run.

| Script | What it does |
|---|---|
| `01_explore_data.py` | Profiles the raw files and surfaces data issues |
| `02_clean_and_answer.py` | Builds clean.duckdb (IST timestamps, city mapping, dedupe, test removal, refund linking); writes the 12 answers, M1 table and margin tables |
| `03_quality_sweep.py` | Extra data-quality checks (all clean) |
| `04_service_and_promo_checks.py` | On-time context, NIGHT15 promo, cancellations |
| `05_breakeven_scenarios.py` | Break-even orders per store-night and what-if scenarios |
| `06_experiment_main.py` | Randomisation, effect, conversion, margin |
| `07_experiment_novelty_adjustment.py` | Weekly novelty, pre-launch adjustment, cities |
| `08_experiment_robustness.py` | AOV, balance, clustered novelty test, total orders, day halo |
| `09_forecast.py` | 4-week night demand forecast |
| `10_build_dashboard_data.py` | Aggregated CSVs and checks for the dashboard |
| `11_report_checks.py` | Hour band x city margins and the fee scenario used in the report |

Dashboard: `cd dashboard`, `pip install -r requirements.txt`, `streamlit run app.py`. It reads only `dashboard/data`, so the raw data is not needed. Tests (from the repo root): `python -m pytest dashboard/tests`.

## Key assumptions

- App timestamps (no offset) are IST; legacy_pos timestamps (Z) are UTC. Verified on 1,547 cross-source duplicate pairs (0-minute difference).
- Refunds are attributed to the base order's IST date, hour and city (refund rows are stamped exactly 6 hours later).
- Night store cost = 16 enabled stores x 56 nights x ₹2,300, spread over night orders.
- On-time means delivered <= promised minutes (night promises 15 minutes, day 10).
- Experiment metrics use all 42,000 assigned users, including users with no orders.

## Limitations

Eight weeks of data; scenarios are what-ifs; cancelled orders carry no cost in the data. See the report for details.

## AI use

A coding agent and a chat assistant helped write and review the code. Every reported number was reconciled with independent checks (stage counts, assertions in code, hand calculations); see section 8 of the report.
