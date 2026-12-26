from pathlib import Path
from time import perf_counter
import struct
import sys
import zlib

import duckdb
import numpy as np
import pandas as pd
from scipy import stats
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent
DB = ROOT / "clean.duckdb"
DAILY_CSV = ROOT / "forecast_daily.csv"
CITY_CSV = ROOT / "forecast_city_summary.csv"
VALIDATION_CSV = ROOT / "forecast_validation.csv"
REPORT = ROOT / "forecast.md"
CHART = ROOT / "night_orders_forecast.png"
START = perf_counter()


def render_chart_from_csv():
    """Render the existing CSV as a two-panel forecast chart without touching data files."""
    frame = pd.read_csv(DAILY_CSV, parse_dates=["date"])
    actual = frame[(frame.period == "actual") & (frame.city == "All cities")].sort_values("date")
    projected = frame[(frame.period == "forecast") & (frame.city == "All cities")].sort_values("date")
    fig, (ax, group_ax) = plt.subplots(2, 1, figsize=(12, 8), sharex=True,
                                       gridspec_kw={"height_ratios": [1.25, 1]})
    fig.subplots_adjust(hspace=0.18, bottom=0.15, top=0.92)
    ax.fill_between(projected.date, projected.lower_95, projected.upper_95,
                    color="#A9B8C8", alpha=0.25, label="95% prediction interval")
    ax.fill_between(projected.date, projected.lower_80, projected.upper_80,
                    color="#6F8FAF", alpha=0.28, label="80% prediction interval")
    ax.plot(actual.date, actual.orders, color="#245B86", linewidth=1.8, label="Actual orders")
    ax.plot(projected.date, projected.orders, color="#D66B3D", linewidth=2.2, label="Forecast")
    ax.axvline(projected.date.min(), color="#66717C", linestyle="--", linewidth=1)
    ax.set_ylabel("Delivered night orders per night")
    ax.grid(axis="y", color="#E3E8ED", linewidth=0.8)
    ax.legend(loc="upper right", ncol=2, frameon=False)
    ax.set_title("Night orders: actual history and 28-night forecast", loc="left", weight="bold")

    group_colors = {"control": "#2F80ED", "free_delivery": "#A23B72"}
    for group, column, label in [
        ("control", "control_pricing_orders", "Control pricing"),
        ("free_delivery", "free_delivery_orders", "Free delivery"),
    ]:
        ax_actual = actual.sort_values("date")
        ax_forecast = projected.sort_values("date")
        group_ax.plot(ax_actual.date, ax_actual[column], color=group_colors[group],
                      linewidth=1.7, label=f"{label} actual")
        group_ax.plot(ax_forecast.date, ax_forecast[column], color=group_colors[group],
                      linewidth=2.0, linestyle="--", label=f"{label} forecast")
    group_ax.axvline(projected.date.min(), color="#66717C", linestyle="--", linewidth=1)
    group_ax.set_title("Assigned-user pricing groups", loc="left", weight="bold")
    group_ax.set_ylabel("Orders per night")
    group_ax.set_xlabel("Date (2026)")
    group_ax.grid(axis="y", color="#E3E8ED", linewidth=0.8)
    group_ax.legend(loc="upper right", ncol=2, frameon=False)
    fig.text(0.5, 0.035,
             "Forecast = average of the last 14 nights; assumes pricing and store count stay as they are.",
             ha="center", va="center", fontsize=10, color="#39434D")
    fig.savefig(CHART, dpi=160, facecolor="white")
    plt.close(fig)


if "--chart-only" in sys.argv:
    render_chart_from_csv()
    print(f"Rewrote {CHART.name} from existing CSVs; forecast CSVs unchanged.", flush=True)
    print("DONE", flush=True)
    raise SystemExit(0)


def progress(message):
    print(f"[{perf_counter() - START:6.1f}s] {message}", flush=True)


def seasonal_naive4(y, horizon):
    """Use the mean of the last four observed values for each weekday."""
    y = np.asarray(y, dtype=float)
    result = []
    for step in range(horizon):
        target_weekday = (len(y) + step) % 7
        same_weekday = y[np.arange(len(y)) % 7 == target_weekday]
        result.append(float(np.mean(same_weekday[-4:])))
    return np.maximum(0.0, np.asarray(result))


def dow_linear(y, horizon):
    """Estimate weekday averages, then extrapolate a linear trend in deseasonalized demand."""
    y = np.asarray(y, dtype=float)
    weekday = np.arange(len(y)) % 7
    profile = np.array([y[weekday == d].mean() for d in range(7)], dtype=float)
    safe_profile = np.where(profile > 0, profile, max(float(y.mean()), 1e-9))
    ratios = y / safe_profile[weekday]
    fit = stats.linregress(np.arange(len(y), dtype=float), ratios)
    future_x = np.arange(len(y), len(y) + horizon, dtype=float)
    trend = fit.intercept + fit.slope * future_x
    future_weekday = future_x.astype(int) % 7
    return np.maximum(0.0, profile[future_weekday] * trend)


def weekly_exp_smoothing(y, horizon, alpha=0.4):
    """For each weekday, apply EWMA across its observed weeks and carry that level forward."""
    y = np.asarray(y, dtype=float)
    levels = []
    for d in range(7):
        values = y[np.arange(len(y)) % 7 == d]
        level = float(values[0])
        for value in values[1:]:
            level = alpha * float(value) + (1.0 - alpha) * level
        levels.append(level)
    future_weekday = np.arange(len(y), len(y) + horizon) % 7
    return np.maximum(0.0, np.asarray(levels)[future_weekday])


METHODS = {
    "seasonal_naive4": seasonal_naive4,
    "dow_linear_trend": dow_linear,
    "weekly_exp_smoothing": weekly_exp_smoothing,
}


def naive_last_2_weeks(y, horizon):
    """Repeat the average daily order count from the last 14 observed nights."""
    return np.repeat(float(np.mean(np.asarray(y, dtype=float)[-14:])), horizon)


def validation_metrics(actual, predicted):
    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)
    abs_error = np.abs(actual - predicted)
    nonzero = actual > 0
    mape = float(np.mean(abs_error[nonzero] / actual[nonzero]) * 100) if nonzero.any() else float("nan")
    return float(abs_error.mean()), mape


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def draw_forecast_png(history, forecast, lower, upper, path):
    """Write a small RGB line chart using only the Python standard library."""
    width, height = 1200, 650
    left, right, top, bottom = 75, 1150, 45, 575
    pixels = bytearray([255, 255, 255] * width * height)

    def set_pixel(x, y, color):
        if 0 <= x < width and 0 <= y < height:
            i = (y * width + x) * 3
            pixels[i:i + 3] = bytes(color)

    def line(x0, y0, x1, y1, color, thickness=1):
        dx, sx = abs(x1 - x0), 1 if x0 < x1 else -1
        dy, sy = -abs(y1 - y0), 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            radius = thickness // 2
            for ox in range(-radius, radius + 1):
                for oy in range(-radius, radius + 1):
                    set_pixel(x0 + ox, y0 + oy, color)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    font = {
        "A":"01110/10001/10001/11111/10001/10001/10001", "B":"11110/10001/10001/11110/10001/10001/11110",
        "C":"01111/10000/10000/10000/10000/10000/01111", "D":"11110/10001/10001/10001/10001/10001/11110",
        "E":"11111/10000/10000/11110/10000/10000/11111", "F":"11111/10000/10000/11110/10000/10000/10000",
        "G":"01111/10000/10000/10111/10001/10001/01111", "H":"10001/10001/10001/11111/10001/10001/10001",
        "I":"11111/00100/00100/00100/00100/00100/11111", "J":"00111/00010/00010/00010/10010/10010/01100",
        "K":"10001/10010/10100/11000/10100/10010/10001", "L":"10000/10000/10000/10000/10000/10000/11111",
        "M":"10001/11011/10101/10101/10001/10001/10001", "N":"10001/11001/10101/10011/10001/10001/10001",
        "O":"01110/10001/10001/10001/10001/10001/01110", "P":"11110/10001/10001/11110/10000/10000/10000",
        "Q":"01110/10001/10001/10001/10101/10010/01101", "R":"11110/10001/10001/11110/10100/10010/10001",
        "S":"01111/10000/10000/01110/00001/00001/11110", "T":"11111/00100/00100/00100/00100/00100/00100",
        "U":"10001/10001/10001/10001/10001/10001/01110", "V":"10001/10001/10001/10001/10001/01010/00100",
        "W":"10001/10001/10001/10101/10101/10101/01010", "X":"10001/10001/01010/00100/01010/10001/10001",
        "Y":"10001/10001/01010/00100/00100/00100/00100", "Z":"11111/00001/00010/00100/01000/10000/11111",
        "0":"01110/10001/10011/10101/11001/10001/01110", "1":"00100/01100/00100/00100/00100/00100/01110",
        "2":"01110/10001/00001/00010/00100/01000/11111", "3":"11110/00001/00001/01110/00001/00001/11110",
        "4":"00010/00110/01010/10010/11111/00010/00010", "5":"11111/10000/10000/11110/00001/00001/11110",
        "6":"01110/10000/10000/11110/10001/10001/01110", "7":"11111/00001/00010/00100/01000/01000/01000",
        "8":"01110/10001/10001/01110/10001/10001/01110", "9":"01110/10001/10001/01111/00001/00001/01110",
        " ":"00000/00000/00000/00000/00000/00000/00000", ":":"00000/00100/00100/00000/00100/00100/00000",
        "-":"00000/00000/00000/11111/00000/00000/00000"
    }

    def text(value, x, y, color=(60, 68, 78), scale=2):
        for char in value.upper():
            glyph = font.get(char, font[" "]).split("/")
            for gy, row in enumerate(glyph):
                for gx, bit in enumerate(row):
                    if bit == "1":
                        for ox in range(scale):
                            for oy in range(scale):
                                set_pixel(x + gx * scale + ox, y + gy * scale + oy, color)
            x += 6 * scale

    history = np.asarray(history, dtype=float)
    forecast = np.asarray(forecast, dtype=float)
    lower = np.asarray(lower, dtype=float)
    upper = np.asarray(upper, dtype=float)
    count = len(history) + len(forecast)
    ymax = max(1.0, float(np.max(np.r_[history, upper])) * 1.08)

    def xy(index, value):
        x = int(left + index * (right - left) / (count - 1))
        y = int(bottom - max(0.0, value) * (bottom - top) / ymax)
        return x, y

    text("NIGHT ORDERS ACTUAL AND FORECAST", left, 12, scale=3)

    for q in range(6):
        y = bottom - q * (bottom - top) // 5
        line(left, y, right, y, (228, 232, 237), 1)
        text(f"{ymax * q / 5:.0f}", 15, y - 7, scale=2)
    line(left, top, left, bottom, (70, 78, 88), 2)
    line(left, bottom, right, bottom, (70, 78, 88), 2)
    boundary_x, _ = xy(len(history) - 1, 0)
    for y in range(top, bottom, 12):
        line(boundary_x, y, boundary_x, min(y + 6, bottom), (110, 118, 128), 1)

    for j in range(len(forecast) - 1):
        x0 = xy(len(history) + j, 0)[0]
        x1 = xy(len(history) + j + 1, 0)[0]
        for x in range(x0, x1 + 1):
            fraction = (x - x0) / max(1, x1 - x0)
            lo = lower[j] + fraction * (lower[j + 1] - lower[j])
            hi = upper[j] + fraction * (upper[j + 1] - upper[j])
            _, ylo = xy(len(history) + j, lo)
            _, yhi = xy(len(history) + j, hi)
            for yy in range(min(yhi, ylo), max(yhi, ylo) + 1):
                set_pixel(x, yy, (238, 241, 245))
    hist_points = [xy(i, v) for i, v in enumerate(history)]
    fore_points = [xy(len(history) + i, v) for i, v in enumerate(forecast)]
    for a, b in zip(hist_points, hist_points[1:]):
        line(*a, *b, (40, 91, 137), 3)
    for a, b in zip(fore_points, fore_points[1:]):
        line(*a, *b, (225, 105, 60), 3)
    line(*hist_points[-1], *fore_points[0], (225, 105, 60), 3)
    for x, y in hist_points[::4]:
        for dx in range(-2, 3):
            for dy in range(-2, 3):
                set_pixel(x + dx, y + dy, (40, 91, 137))
    for x, y in fore_points[::3]:
        for dx in range(-2, 3):
            for dy in range(-2, 3):
                set_pixel(x + dx, y + dy, (225, 105, 60))
    text("SEP 28", left, bottom + 16, scale=2)
    text("NOV 22", boundary_x - 42, bottom + 16, scale=2)
    text("DEC 20", right - 75, bottom + 16, scale=2)
    line(right - 330, top - 15, right - 305, top - 15, (40, 91, 137), 3)
    text("ACTUAL", right - 295, top - 22, scale=2)
    line(right - 190, top - 15, right - 165, top - 15, (225, 105, 60), 3)
    text("FORECAST", right - 155, top - 22, scale=2)

    raw = b"".join(b"\x00" + pixels[y * width * 3:(y + 1) * width * 3] for y in range(height))
    png = (b"\x89PNG\r\n\x1a\n" +
           png_chunk(b"IHDR", struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0)) +
           png_chunk(b"IDAT", zlib.compress(raw, 6)) +
           png_chunk(b"IEND", b""))
    Path(path).write_bytes(png)


progress("Reading cleaned delivered night orders")
con = duckdb.connect(str(DB), read_only=True)
raw = con.execute("""SELECT CAST(o.created_ist_clean AS DATE) AS order_date,
       o.city_clean_final AS city, a.experiment_group, count(*) AS night_orders
FROM orders_clean o
JOIN raw_experiment_assignment a USING (customer_id)
WHERE o.since_launch AND o.is_night
GROUP BY 1,2,3
ORDER BY 1,2,3""").fetchdf()
assignment = con.execute("SELECT experiment_group,count(*) AS users FROM raw_experiment_assignment GROUP BY 1").fetchdf()
store_counts = con.execute("""SELECT city,count(*) FILTER (WHERE lower(trim(night_enabled))='true') AS enabled_stores
FROM raw_stores GROUP BY 1 ORDER BY 1""").fetchdf()
con.close()

launch = pd.Timestamp("2026-09-28")
history_dates = pd.date_range(launch, periods=56, freq="D")
forecast_dates = pd.date_range(history_dates[-1] + pd.Timedelta(days=1), periods=28, freq="D")
cities = sorted(raw.city.dropna().unique().tolist())
groups = ["control", "free_delivery"]
if set(assignment.experiment_group) != set(groups):
    raise RuntimeError(f"Unexpected experiment groups: {assignment.to_dict('records')}")
assignment_n = dict(zip(assignment.experiment_group, assignment.users.astype(int)))
if assignment_n.get("free_delivery") != 21098 or assignment_n.get("control") != 20902:
    raise AssertionError(f"Assignment totals unexpected: {assignment_n}")

index = pd.MultiIndex.from_product([history_dates, cities], names=["date", "city"])
city_daily = (raw.groupby(["order_date", "city"], as_index=True).night_orders.sum()
              .reindex(index, fill_value=0).rename("orders").reset_index())
history_matrix = city_daily.pivot(index="date", columns="city", values="orders").reindex(history_dates)[cities]
total_history = history_matrix.sum(axis=1).to_numpy(dtype=float)
if len(history_matrix) != 56 or int(total_history.sum()) != int(raw.night_orders.sum()):
    raise AssertionError("Zero-filled 56-night history does not reconcile to orders_clean")

progress("Validating three methods on the first 42 nights and last 14 nights")
validation_rows = []
validation_predictions = {}
series_by_city = {city: history_matrix[city].to_numpy(dtype=float) for city in cities}
series_by_city["All cities"] = total_history
for method_name, method in METHODS.items():
    validation_predictions[method_name] = {}
    for city, values in series_by_city.items():
        train, actual = values[:42], values[42:]
        predicted = method(train, 14)
        validation_predictions[method_name][city] = predicted
        mae, mape = validation_metrics(actual, predicted)
        validation_rows.append({"method": method_name, "city": city, "mae_orders": mae,
                                "mape_percent": mape, "beats_last_2_weeks_average": None})
for city, values in series_by_city.items():
    train, actual = values[:42], values[42:]
    baseline = np.repeat(float(np.mean(train[-14:])), 14)
    validation_predictions.setdefault("naive_last_2_weeks_average", {})[city] = baseline
    mae, mape = validation_metrics(actual, baseline)
    validation_rows.append({"method": "naive_last_2_weeks_average", "city": city,
                            "mae_orders": mae, "mape_percent": mape,
                            "beats_last_2_weeks_average": False})
validation = pd.DataFrame(validation_rows)
baseline_by_city = validation[validation.method == "naive_last_2_weeks_average"].set_index("city").mae_orders
for method_name in METHODS:
    sel = validation.method == method_name
    validation.loc[sel, "beats_last_2_weeks_average"] = validation.loc[sel, "city"].map(
        lambda city: bool(validation.loc[sel & (validation.city == city), "mae_orders"].iloc[0] < baseline_by_city[city]))
total_scores = validation[validation.city == "All cities"]
best_method_name = str(total_scores.sort_values("mae_orders").iloc[0].method)
best_method = METHODS.get(best_method_name, naive_last_2_weeks)
best_total_mae = float(total_scores.loc[total_scores.method == best_method_name, "mae_orders"].iloc[0])
baseline_total_mae = float(baseline_by_city["All cities"])
best_seasonal_model_mae = float(total_scores[total_scores.method.isin(METHODS)].mae_orders.min())

progress(f"Selected {best_method_name}; forecasting city and assignment-group paths")
series_by_city = {city: history_matrix[city].to_numpy(dtype=float) for city in cities}
group_history = {}
group_forecasts = {}
for city in cities:
    for group in groups:
        filtered = raw[(raw.city == city) & (raw.experiment_group == group)]
        counts = filtered.groupby("order_date").night_orders.sum().reindex(history_dates, fill_value=0)
        values = counts.to_numpy(dtype=float)
        group_history[(city, group)] = values
        group_forecasts[(city, group)] = best_method(values, 28)
blended_city_forecasts = {
    city: group_forecasts[(city, "control")] + group_forecasts[(city, "free_delivery")]
    for city in cities
}

residual_matrix = np.column_stack([
    history_matrix[city].to_numpy(dtype=float)[42:] - validation_predictions[best_method_name][city]
    for city in cities
])
residual_matrix = residual_matrix - residual_matrix.mean(axis=0, keepdims=True)
bootstrap_rng = np.random.default_rng(77123)
bootstrap_draws = 1000
simulated = np.zeros((bootstrap_draws, 28, len(cities)), dtype=float)
for draw in range(bootstrap_draws):
    sampled_days = bootstrap_rng.integers(0, len(residual_matrix), size=28)
    for city_index, city in enumerate(cities):
        simulated[draw, :, city_index] = np.maximum(
            0.0, blended_city_forecasts[city] + residual_matrix[sampled_days, city_index])
simulated_total = simulated.sum(axis=2)

daily_rows = []
for date_index, date in enumerate(history_dates):
    for city in cities:
        daily_rows.append({"date": date.date(), "period": "actual", "city": city,
                           "orders": int(history_matrix.loc[date, city]),
                           "control_pricing_orders": int(group_history[(city, "control")][date_index]),
                           "free_delivery_orders": int(group_history[(city, "free_delivery")][date_index]),
                           "lower_80": np.nan, "upper_80": np.nan, "lower_95": np.nan, "upper_95": np.nan,
                           "method": "actual"})
    total_control = sum(group_history[(city, "control")][date_index] for city in cities)
    total_free = sum(group_history[(city, "free_delivery")][date_index] for city in cities)
    daily_rows.append({"date": date.date(), "period": "actual", "city": "All cities",
                       "orders": int(total_history[date_index]),
                       "control_pricing_orders": int(total_control), "free_delivery_orders": int(total_free),
                       "lower_80": np.nan, "upper_80": np.nan, "lower_95": np.nan, "upper_95": np.nan,
                       "method": "actual"})

summary_rows = []
for city_index, city in enumerate(cities):
    city_point = blended_city_forecasts[city]
    city_sim = simulated[:, :, city_index]
    low80, high80 = np.quantile(city_sim, [0.10, 0.90], axis=0)
    low95, high95 = np.quantile(city_sim, [0.025, 0.975], axis=0)
    for date_index, date in enumerate(forecast_dates):
        daily_rows.append({"date": date.date(), "period": "forecast", "city": city,
                           "orders": float(city_point[date_index]),
                           "control_pricing_orders": float(group_forecasts[(city, "control")][date_index]),
                           "free_delivery_orders": float(group_forecasts[(city, "free_delivery")][date_index]),
                           "lower_80": float(low80[date_index]), "upper_80": float(high80[date_index]),
                           "lower_95": float(low95[date_index]), "upper_95": float(high95[date_index]),
                           "method": best_method_name})
    enabled = int(store_counts.loc[store_counts.city == city, "enabled_stores"].iloc[0])
    total_orders = float(city_point.sum())
    variable_margin = total_orders * 48.71
    fixed_cost = enabled * 28 * 2300
    totals_sim = city_sim.sum(axis=1)
    summary_rows.append({"city": city, "enabled_stores": enabled, "forecast_28_night_orders": total_orders,
                         "control_pricing_orders": float(group_forecasts[(city, "control")].sum()),
                         "free_delivery_orders": float(group_forecasts[(city, "free_delivery")].sum()),
                         "orders_per_store_night": total_orders / (enabled * 28),
                         "break_even_orders_per_store_night": 2300 / 48.71,
                         "variable_contribution_at_48_71": variable_margin, "fixed_store_cost": fixed_cost,
                         "forecast_margin_after_store_cost": variable_margin - fixed_cost,
                         "total_lower_80": float(np.quantile(totals_sim, .10)),
                         "total_upper_80": float(np.quantile(totals_sim, .90)),
                         "total_lower_95": float(np.quantile(totals_sim, .025)),
                         "total_upper_95": float(np.quantile(totals_sim, .975))})
for date_index, date in enumerate(forecast_dates):
    daily_rows.append({"date": date.date(), "period": "forecast", "city": "All cities",
                       "orders": float(sum(blended_city_forecasts[c][date_index] for c in cities)),
                       "control_pricing_orders": float(sum(group_forecasts[(c, "control")][date_index] for c in cities)),
                       "free_delivery_orders": float(sum(group_forecasts[(c, "free_delivery")][date_index] for c in cities)),
                       "lower_80": float(np.quantile(simulated_total[:, date_index], .10)),
                       "upper_80": float(np.quantile(simulated_total[:, date_index], .90)),
                       "lower_95": float(np.quantile(simulated_total[:, date_index], .025)),
                       "upper_95": float(np.quantile(simulated_total[:, date_index], .975)),
                       "method": best_method_name})

overall_orders = float(sum(blended_city_forecasts[city].sum() for city in cities))
overall_sim = simulated_total.sum(axis=1)
overall_fixed = int(store_counts.enabled_stores.sum()) * 28 * 2300
summary_rows.append({"city": "All cities", "enabled_stores": int(store_counts.enabled_stores.sum()),
                     "forecast_28_night_orders": overall_orders,
                     "control_pricing_orders": float(sum(group_forecasts[(c, "control")].sum() for c in cities)),
                     "free_delivery_orders": float(sum(group_forecasts[(c, "free_delivery")].sum() for c in cities)),
                     "orders_per_store_night": overall_orders / (int(store_counts.enabled_stores.sum()) * 28),
                     "break_even_orders_per_store_night": 2300 / 48.71,
                     "variable_contribution_at_48_71": overall_orders * 48.71,
                     "fixed_store_cost": overall_fixed,
                     "forecast_margin_after_store_cost": overall_orders * 48.71 - overall_fixed,
                     "total_lower_80": float(np.quantile(overall_sim, .10)),
                     "total_upper_80": float(np.quantile(overall_sim, .90)),
                     "total_lower_95": float(np.quantile(overall_sim, .025)),
                     "total_upper_95": float(np.quantile(overall_sim, .975))})

daily = pd.DataFrame(daily_rows).sort_values(["date", "city"], kind="stable")
summary = pd.DataFrame(summary_rows)
daily.to_csv(DAILY_CSV, index=False)
summary.to_csv(CITY_CSV, index=False)
validation.to_csv(VALIDATION_CSV, index=False)

all_actual = total_history
all_forecast = np.array([sum(blended_city_forecasts[c][i] for c in cities) for i in range(28)])
all_low95 = np.quantile(simulated_total, .025, axis=0)
all_high95 = np.quantile(simulated_total, .975, axis=0)
render_chart_from_csv()

summary_index = summary.set_index("city")
total_summary = summary_index.loc["All cities"]
validation_table = validation[["method", "city", "mae_orders", "mape_percent", "beats_last_2_weeks_average"]].copy()
validation_table["mae_orders"] = validation_table.mae_orders.map(lambda x: f"{x:.2f}")
validation_table["mape_percent"] = validation_table.mape_percent.map(lambda x: f"{x:.2f}%")
validation_table["beats_last_2_weeks_average"] = validation_table.beats_last_2_weeks_average.map(
    lambda x: "baseline" if pd.isna(x) else ("yes" if bool(x) else "no"))
exp_totals = summary[summary.city == "All cities"].iloc[0]

report_lines = [
    "# Night-order forecast", "",
    f"History is zero-filled for {history_dates[0].date()} through {history_dates[-1].date()} ({len(history_dates)} nights); forecast dates are {forecast_dates[0].date()} through {forecast_dates[-1].date()} ({len(forecast_dates)} nights).",
    f"The history contains {int(total_history.sum()):,} delivered night orders across {len(cities)} cities.", "",
    "## Methods", "",
    "- Seasonal naive: each future date uses the average of the last four observed values for that weekday.",
    "- Weekday profile with linear trend: estimate each weekday's average, then linearly extend the trend in demand relative to that weekday profile.",
    "- Weekly seasonal exponential smoothing: for each weekday, smooth its weekly observations with alpha=0.4 and carry the final level forward.",
    "- Validation holds out the last 14 nights, trains on the first 42, and scores the fixed 14-night predictions with MAE and MAPE.",
    "- MAPE is computed on held-out dates with positive actual orders; the zero-filled panel is retained for all other calculations.", "",
    f"## Validation (selected method: {best_method_name})", "",
    (f"The naive last-two-weeks average had the lowest all-city held-out MAE ({best_total_mae:.2f} orders/night) and is selected for the forecast; the best seasonal candidate had MAE {best_seasonal_model_mae:.2f}."
     if best_method_name == "naive_last_2_weeks_average" else
     f"Selected by lowest all-city held-out MAE ({best_total_mae:.2f} orders/night). The naive last-two-weeks-average baseline MAE was {baseline_total_mae:.2f}."),
    "",
    "| Method | City | MAE (orders/night) | MAPE | Beats last-two-weeks average? |",
    "|---|---|---:|---:|---|",
]
for row in validation.itertuples(index=False):
    beats = "baseline" if pd.isna(row.beats_last_2_weeks_average) else ("yes" if bool(row.beats_last_2_weeks_average) else "no")
    report_lines.append(f"| {row.method} | {row.city} | {row.mae_orders:.2f} | {row.mape_percent:.2f}% | {beats} |")
report_lines += [
    "",
    "## Four-week forecast and intervals", "",
    "Daily forecast rows and city/overall 28-night totals are in the CSVs. The 80% and 95% intervals use 1,000 bootstrap draws of 14 held-out residual date-vectors, sampled with replacement and added to the forecast; negative simulated order counts are clipped to zero.",
    "",
    f"Overall 28-night orders: {total_summary.forecast_28_night_orders:.1f}; 80% interval [{total_summary.total_lower_80:.1f}, {total_summary.total_upper_80:.1f}]; 95% interval [{total_summary.total_lower_95:.1f}, {total_summary.total_upper_95:.1f}].",
    "",
    "| City | Forecast orders | 80% interval | 95% interval | Orders/store-night | Break-even orders/store-night | Forecast margin after store cost |",
    "|---|---:|---:|---:|---:|---:|---:|",
]
for row in summary.itertuples(index=False):
    report_lines.append(f"| {row.city} | {row.forecast_28_night_orders:.1f} | [{row.total_lower_80:.1f}, {row.total_upper_80:.1f}] | [{row.total_lower_95:.1f}, {row.total_upper_95:.1f}] | {row.orders_per_store_night:.1f} | {row.break_even_orders_per_store_night:.1f} | ₹{row.forecast_margin_after_store_cost:,.0f} |")
report_lines += [
    "",
    f"Economics use ₹48.71 variable contribution per night order before store cost and a fixed ₹2,300 per enabled store-night ({int(store_counts.enabled_stores.sum())} stores × 28 nights = ₹{overall_fixed:,.0f}). Overall forecast margin after fixed store cost is ₹{total_summary.forecast_margin_after_store_cost:,.0f}.",
    "",
    "## Experiment-aware pricing view", "",
    "Forecasts are fit separately to assigned control-pricing and free-delivery users and then added for the blended total. This uses each group's recent trajectory and does not carry the early-week lift forward as a fixed uplift. Assumption: current pricing remains in place (control pricing for assigned controls and free delivery for assigned free-delivery users).",
    "",
    f"Control-pricing forecast: {exp_totals.control_pricing_orders:.1f} orders; free-delivery forecast: {exp_totals.free_delivery_orders:.1f}; blended: {exp_totals.forecast_28_night_orders:.1f}.",
    "",
    "## Files", "",
    f"- {DAILY_CSV.name}: zero-filled 56-night actual history and 28-night forecast, by city and overall.",
    f"- {CITY_CSV.name}: 28-night city and overall totals, intervals, store-night rates, and economics.",
    f"- {VALIDATION_CSV.name}: MAE and MAPE by method and city/overall.",
    f"- {CHART.name}: actual history, forecast and 95% interval chart.", "",
    "## Plain-English summary", "",
    (f"1. The lowest-error 42/14 method was the last-two-weeks average (MAE {best_total_mae:.1f}); the best seasonal model had MAE {best_seasonal_model_mae:.1f}."
     if best_method_name == "naive_last_2_weeks_average" else
     f"1. The best 42/14 holdout method was {best_method_name} (MAE {best_total_mae:.1f}); the last-two-weeks average MAE was {baseline_total_mae:.1f}."),
    f"2. The blended 28-night forecast is {total_summary.forecast_28_night_orders:.0f} orders, or {total_summary.orders_per_store_night:.1f} per enabled store-night versus {total_summary.break_even_orders_per_store_night:.1f} to break even.",
    f"3. At ₹48.71 variable contribution per order, forecast contribution after ₹{overall_fixed:,.0f} fixed store cost is ₹{total_summary.forecast_margin_after_store_cost:,.0f}.",
    "4. The pricing-aware forecast sums separate control and free-delivery group forecasts, assumes current pricing stays in place, and does not extend the week-one lift as a constant.",
    "5. Limits: only eight weeks of history; promotions and holidays are not modeled; 28 nights ahead is a long forecast from 56 observed nights.",
]
REPORT.write_text("\n".join(report_lines) + "\n", encoding="utf-8")

progress(f"Wrote {DAILY_CSV.name}, {CITY_CSV.name}, {VALIDATION_CSV.name}, {CHART.name}, and {REPORT.name}")
print(f"Forecast period total: {total_summary.forecast_28_night_orders:.1f} orders; margin INR {total_summary.forecast_margin_after_store_cost:,.0f}", flush=True)
print(f"Runtime: {perf_counter() - START:.1f}s", flush=True)
print("DONE", flush=True)
