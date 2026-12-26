# Night-order forecast

History is zero-filled for 2026-09-28 through 2026-11-22 (56 nights); forecast dates are 2026-11-23 through 2026-12-20 (28 nights).
The history contains 29,343 delivered night orders across 4 cities.

## Methods

- Seasonal naive: each future date uses the average of the last four observed values for that weekday.
- Weekday profile with linear trend: estimate each weekday's average, then linearly extend the trend in demand relative to that weekday profile.
- Weekly seasonal exponential smoothing: for each weekday, smooth its weekly observations with alpha=0.4 and carry the final level forward.
- Validation holds out the last 14 nights, trains on the first 42, and scores the fixed 14-night predictions with MAE and MAPE.
- MAPE is computed on held-out dates with positive actual orders; the zero-filled panel is retained for all other calculations.

## Validation (selected method: naive_last_2_weeks_average)

The naive last-two-weeks average had the lowest all-city held-out MAE (14.50 orders/night) and is selected for the forecast; the best seasonal candidate had MAE 17.78.

| Method | City | MAE (orders/night) | MAPE | Beats last-two-weeks average? |
|---|---|---:|---:|---|
| seasonal_naive4 | Bengaluru | 10.18 | 6.34% | no |
| seasonal_naive4 | Gurugram | 6.75 | 7.59% | no |
| seasonal_naive4 | Hyderabad | 7.57 | 9.10% | no |
| seasonal_naive4 | Mumbai | 15.82 | 10.36% | no |
| seasonal_naive4 | All cities | 18.29 | 3.70% | no |
| dow_linear_trend | Bengaluru | 13.28 | 7.72% | no |
| dow_linear_trend | Gurugram | 6.35 | 7.06% | no |
| dow_linear_trend | Hyderabad | 5.84 | 6.66% | yes |
| dow_linear_trend | Mumbai | 17.12 | 10.73% | no |
| dow_linear_trend | All cities | 22.49 | 4.40% | no |
| weekly_exp_smoothing | Bengaluru | 10.27 | 6.40% | no |
| weekly_exp_smoothing | Gurugram | 5.67 | 6.38% | no |
| weekly_exp_smoothing | Hyderabad | 6.65 | 8.11% | yes |
| weekly_exp_smoothing | Mumbai | 15.04 | 9.96% | yes |
| weekly_exp_smoothing | All cities | 17.78 | 3.61% | no |
| naive_last_2_weeks_average | Bengaluru | 10.04 | 6.27% | no |
| naive_last_2_weeks_average | Gurugram | 5.21 | 5.82% | no |
| naive_last_2_weeks_average | Hyderabad | 7.54 | 9.15% | no |
| naive_last_2_weeks_average | Mumbai | 15.35 | 9.95% | no |
| naive_last_2_weeks_average | All cities | 14.50 | 2.94% | no |

## Four-week forecast and intervals

Daily forecast rows and city/overall 28-night totals are in the CSVs. The 80% and 95% intervals use 1,000 bootstrap draws of 14 held-out residual date-vectors, sampled with replacement and added to the forecast; negative simulated order counts are clipped to zero.

Overall 28-night orders: 14210.0; 80% interval [14063.0, 14349.1]; 95% interval [13988.0, 14429.0].

| City | Forecast orders | 80% interval | 95% interval | Orders/store-night | Break-even orders/store-night | Forecast margin after store cost |
|---|---:|---:|---:|---:|---:|---:|
| Bengaluru | 4794.0 | [4710.0, 4888.0] | [4655.0, 4931.0] | 42.8 | 47.2 | ₹-24,084 |
| Gurugram | 2562.0 | [2514.0, 2609.0] | [2492.0, 2632.0] | 22.9 | 47.2 | ₹-132,805 |
| Hyderabad | 2416.0 | [2358.0, 2472.1] | [2323.0, 2501.0] | 21.6 | 47.2 | ₹-139,917 |
| Mumbai | 4438.0 | [4302.9, 4560.1] | [4246.0, 4628.0] | 39.6 | 47.2 | ₹-41,425 |
| All cities | 14210.0 | [14063.0, 14349.1] | [13988.0, 14429.0] | 31.7 | 47.2 | ₹-338,231 |

Economics use ₹48.71 variable contribution per night order before store cost and a fixed ₹2,300 per enabled store-night (16 stores × 28 nights = ₹1,030,400). Overall forecast margin after fixed store cost is ₹-338,231.

## Experiment-aware pricing view

Forecasts are fit separately to assigned control-pricing and free-delivery users and then added for the blended total. This uses each group's recent trajectory and does not carry the early-week lift forward as a fixed uplift. Assumption: current pricing remains in place (control pricing for assigned controls and free delivery for assigned free-delivery users).

Control-pricing forecast: 6944.0 orders; free-delivery forecast: 7266.0; blended: 14210.0.

## Files

- forecast_daily.csv: zero-filled 56-night actual history and 28-night forecast, by city and overall.
- forecast_city_summary.csv: 28-night city and overall totals, intervals, store-night rates, and economics.
- forecast_validation.csv: MAE and MAPE by method and city/overall.
- night_orders_forecast.png: actual history, forecast and 95% interval chart.

## Plain-English summary

1. The lowest-error 42/14 method was the last-two-weeks average (MAE 14.5); the best seasonal model had MAE 17.8.
2. The blended 28-night forecast is 14210 orders, or 31.7 per enabled store-night versus 47.2 to break even.
3. At ₹48.71 variable contribution per order, forecast contribution after ₹1,030,400 fixed store cost is ₹-338,231.
4. The pricing-aware forecast sums separate control and free-delivery group forecasts, assumes current pricing stays in place, and does not extend the week-one lift as a constant.
5. Limits: only eight weeks of history; promotions and holidays are not modeled; 28 nights ahead is a long forecast from 56 observed nights.
