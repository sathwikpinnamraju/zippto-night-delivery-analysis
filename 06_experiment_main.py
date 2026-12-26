from pathlib import Path
import duckdb
import pandas as pd
import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "clean.duckdb"
OUTPUT_PATH = ROOT / "experiment_part1.md"
LAUNCH_DATE = "2026-09-28"
BOOTSTRAP_REPS = 10000
RNG = np.random.default_rng(20261221)

con = duckdb.connect(str(DB_PATH), read_only=True)

# Inspect the catalog first so schema mismatches are obvious instead of silently ignored.
catalog = con.execute("""SELECT table_name,column_name,data_type
  FROM information_schema.columns
  WHERE table_schema='main'
  ORDER BY table_name,ordinal_position""").fetchdf()
print("## Database tables and columns")
for table, frame in catalog.groupby("table_name", sort=True):
    print(f"{table}: " + ", ".join(f"{r.column_name} {r.data_type}" for r in frame.itertuples()))

required = {
    "orders_clean": {"order_id", "customer_id", "created_ist_clean", "city_clean_final", "hour_clean", "is_night", "since_launch", "gmv_num", "discount_num", "delivery_fee_num"},
    "refunds_clean": {"base_order_id", "base_created_ist", "base_city_clean", "gmv_num"},
    "raw_experiment_assignment": {"customer_id", "experiment_group"},
    "raw_cost_rider_by_hour": {"hour", "rider_cost_per_order"},
}
for table, needed in required.items():
    available = set(catalog.loc[catalog.table_name == table, "column_name"])
    missing = needed - available
    if missing:
        raise RuntimeError(f"Missing table/columns in {table}: {sorted(missing)}")

# One row per assigned user, including users with no qualifying orders.
user_sql = f"""WITH orders AS (
  SELECT o.customer_id,
    count(*) FILTER(WHERE o.is_night) AS night_orders,
    count(*) FILTER(WHERE NOT o.is_night) AS day_orders,
    avg(o.gmv_num) FILTER(WHERE o.is_night) AS night_aov,
    sum(o.gmv_num) FILTER(WHERE o.is_night) AS night_gmv,
    sum(o.discount_num) FILTER(WHERE o.is_night) AS night_discount,
    sum(o.delivery_fee_num) FILTER(WHERE o.is_night) AS night_delivery_fee,
    sum(try_cast(c.rider_cost_per_order AS DOUBLE)) FILTER(WHERE o.is_night) AS night_rider_cost,
    count(*) FILTER(WHERE o.is_night AND o.delivered_minutes_num<=o.promised_minutes_num) AS night_ontime
  FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
  WHERE o.since_launch GROUP BY o.customer_id
), refunds AS (
  SELECT o.customer_id,sum(r.gmv_num) AS night_refund_gmv
  FROM refunds_clean r JOIN orders_clean o ON o.order_id=r.base_order_id
  WHERE o.since_launch AND o.is_night GROUP BY o.customer_id
)
SELECT a.customer_id,a.experiment_group,
  coalesce(o.night_orders,0)::DOUBLE night_orders,
  coalesce(o.day_orders,0)::DOUBLE day_orders,
  coalesce(o.night_aov,0)::DOUBLE night_aov,
  coalesce(o.night_gmv,0)::DOUBLE night_gmv,
  coalesce(o.night_discount,0)::DOUBLE night_discount,
  coalesce(o.night_delivery_fee,0)::DOUBLE night_delivery_fee,
  coalesce(o.night_rider_cost,0)::DOUBLE night_rider_cost,
  coalesce(o.night_ontime,0)::DOUBLE night_ontime,
  coalesce(r.night_refund_gmv,0)::DOUBLE night_refund_gmv
FROM raw_experiment_assignment a
LEFT JOIN orders o USING(customer_id)
LEFT JOIN refunds r USING(customer_id)
ORDER BY a.customer_id"""
print("\n## User-level metric SQL")
print(user_sql)
users = con.execute(user_sql).fetchdf()
con.close()

if users.customer_id.nunique() != len(users):
    raise RuntimeError("Experiment assignment does not have exactly one row per customer")
if len(users) != 42000:
    print(f"Note: observed assigned-user rows = {len(users)} (expected 42,000 from the task brief)")

# Analysis helpers. All intervals are two-sided 95% normal/delta intervals unless noted.
def mean_ci(x):
    x = np.asarray(x, dtype=float)
    n = x.size
    mean = float(x.mean()) if n else float("nan")
    se = float(x.std(ddof=1) / np.sqrt(n)) if n > 1 else float("nan")
    return mean, mean - 1.96 * se, mean + 1.96 * se, se

def prop_ci(x):
    x = np.asarray(x, dtype=float)
    n = x.size
    p = float(x.mean()) if n else float("nan")
    se = float(np.sqrt(p * (1 - p) / n)) if n else float("nan")
    return p, p - 1.96 * se, p + 1.96 * se, se

def diff_test(x_t, x_c, binary=False):
    x_t = np.asarray(x_t, dtype=float); x_c = np.asarray(x_c, dtype=float)
    d = float(x_t.mean() - x_c.mean())
    if binary:
        pt, pc = x_t.mean(), x_c.mean()
        se = np.sqrt(pt*(1-pt)/len(x_t) + pc*(1-pc)/len(x_c))
        p_pool = (x_t.sum()+x_c.sum())/(len(x_t)+len(x_c))
        se_test = np.sqrt(p_pool*(1-p_pool)*(1/len(x_t)+1/len(x_c)))
        z = d/se_test if se_test else 0.0
        pval = float(2*stats.norm.sf(abs(z)))
    else:
        se = np.sqrt(x_t.var(ddof=1)/len(x_t) + x_c.var(ddof=1)/len(x_c))
        z = d/se if se else 0.0
        pval = float(2*stats.norm.sf(abs(z)))
    return d, float(d-1.96*se), float(d+1.96*se), float(z), pval

def bootstrap_lift(t, c, reps=BOOTSTRAP_REPS):
    t=np.asarray(t,float); c=np.asarray(c,float)
    draws=[]
    for _ in range(reps):
        mt=RNG.choice(t,size=len(t),replace=True).mean()
        mc=RNG.choice(c,size=len(c),replace=True).mean()
        if mc: draws.append((mt/mc-1)*100)
    return float(np.percentile(draws,2.5)),float(np.percentile(draws,97.5))

groups = {g: users.loc[users.experiment_group == g].copy() for g in sorted(users.experiment_group.unique())}
if "free_delivery" not in groups or "control" not in groups:
    raise RuntimeError(f"Expected free_delivery and control groups; got {list(groups)}")
t, c = groups["free_delivery"], groups["control"]

lines=[]
lines.append("# Experiment analysis: Part 1")
lines.append(f"Assigned users: {len(users):,}; all assigned users are included, including zero-order users.")
lines.append("Refund rows are attributed to each base order's city/date/hour through `refunds_clean` joined to `orders_clean`.")
lines.append("## Results")

# SRM exact 50/50 chi-square goodness of fit.
counts=users.experiment_group.value_counts()
obs=np.array([counts.get("free_delivery",0),counts.get("control",0)])
srm=stats.chisquare(obs,f_exp=np.repeat(obs.sum()/2,2))
srm_code="""counts = assignment.groupby('experiment_group').size(); scipy.stats.chisquare([free_n, control_n], f_exp=[total/2,total/2])"""
lines.append(f"- **SRM:** free_delivery={obs[0]:,}, control={obs[1]:,}; chi-square={srm.statistic:.6f}, p={srm.pvalue:.8g}. Code: `{srm_code}`")
print(lines[-1])

night_t=t.night_orders.to_numpy(); night_c=c.night_orders.to_numpy()
mt,lo,hi,se=mean_ci(night_t); mc,clo,chi,cse=mean_ci(night_c)
d,dl,dh,z,p=diff_test(night_t,night_c)
lift=(mt/mc-1)*100 if mc else np.nan
lci=bootstrap_lift(night_t,night_c)
q12=f"free_delivery={mt:.8f} night orders/assigned user (95% CI {lo:.8f},{hi:.8f}); control={mc:.8f} (95% CI {clo:.8f},{chi:.8f}); lift={lift:.4f}% (bootstrap 95% CI {lci[0]:.4f}%,{lci[1]:.4f}%); difference={d:.8f} (delta 95% CI {dl:.8f},{dh:.8f}); p={p:.8g}. Code: user-level mean, Welch-style delta SE and bootstrap ratio lift (10,000 resamples)."
lines.append("- **Q12:** "+q12); print(lines[-1])

conv_t=(t.night_orders.to_numpy()>0).astype(float); conv_c=(c.night_orders.to_numpy()>0).astype(float)
pt,ptl,pth,_=prop_ci(conv_t); pc,pcl,pch,_=prop_ci(conv_c)
cd,cdl,cdh,cz,cp=diff_test(conv_t,conv_c,binary=True)
lines.append(f"- **Night conversion:** free_delivery={pt:.6%} (95% CI {ptl:.6%} to {pth:.6%}); control={pc:.6%} (95% CI {pcl:.6%} to {pch:.6%}); difference={cd:.6%} (95% CI {cdl:.6%} to {cdh:.6%}); pooled two-proportion z={cz:.5f}, p={cp:.8g}.")
print(lines[-1])

# Night AOV and contribution margin before fixed store cost.
for g,df in groups.items():
    night_orders=df.night_orders.sum()
    gmv=df.night_gmv.sum(); discount=df.night_discount.sum(); fee=df.night_delivery_fee.sum()
    revenue=.22*(gmv-discount)+fee
    rider=df.night_rider_cost.sum(); packaging=7.0*night_orders
    margin=revenue-rider-packaging
    aov=gmv/night_orders if night_orders else np.nan
    m_per=margin/night_orders if night_orders else np.nan
    m_user=margin/len(df)
    lines.append(f"- **{g} night economics (before fixed store cost):** night orders={night_orders:,.0f}; AOV={aov:.4f}; GMV={gmv:.2f}; discount={discount:.2f}; delivery fees={fee:.2f}; net revenue={revenue:.2f}; rider={rider:.2f}; packaging={packaging:.2f}; margin={margin:.2f}; margin/night order={m_per:.4f}; margin/assigned user={m_user:.4f}; attributed refund GMV={df.night_refund_gmv.sum():.2f}.")
    print(lines[-1])

# Day orders/user (delta method), for day cannibalisation/halo comparison.
day_t=t.day_orders.to_numpy(); day_c=c.day_orders.to_numpy()
dd,ddl,ddh,dz,dp=diff_test(day_t,day_c)
lines.append(f"- **Day orders per assigned user:** free_delivery={day_t.mean():.6f}; control={day_c.mean():.6f}; difference={dd:.6f} (95% CI {ddl:.6f} to {ddh:.6f}); p={dp:.8g}.")
print(lines[-1])

lines.append("## Code and data notes")
lines.append("SQL is printed at runtime under `User-level metric SQL`. User-level outcome metrics retain zero-order assigned customers through a left join. Margin here is before the fixed night store cost, as requested.")
OUTPUT_PATH.write_text("\\n".join(lines)+"\\n",encoding="utf-8")
print(f"Wrote {OUTPUT_PATH.name}")
print("DONE")
