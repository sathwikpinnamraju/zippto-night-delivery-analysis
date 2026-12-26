from pathlib import Path
import duckdb
import pandas as pd
import numpy as np
from scipy import stats
from scipy.stats import chi2

ROOT=Path(__file__).resolve().parent
DB=ROOT/'clean.duckdb'
OUT=ROOT/'experiment_part2.md'
LAUNCH='2026-09-28'
NBOOT=5000
rng=np.random.default_rng(271828)
con=duckdb.connect(str(DB),read_only=True)

catalog=con.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='main'").fetchdf()
needed={'orders_clean':{'customer_id','created_ist_clean','since_launch','is_night','gmv_num','discount_num','delivery_fee_num','hour_clean','city_clean_final'},'refunds_clean':{'base_order_id','gmv_num'},'raw_experiment_assignment':{'customer_id','experiment_group'},'raw_cost_rider_by_hour':{'hour','rider_cost_per_order'},'raw_customers':{'customer_id','city'}}
for t,cols in needed.items():
    got=set(catalog.loc[catalog.table_name==t,'column_name'])
    if cols-got: raise RuntimeError(f'{t} missing columns: {sorted(cols-got)}')

# The panel has one record per assigned user. Missing user-week activity becomes zero.
panel_sql="""WITH pre AS (
 SELECT customer_id,count(*) pre_orders FROM orders_clean
 WHERE created_ist_clean<TIMESTAMP '2026-09-28 00:00:00' GROUP BY 1),
launch_orders AS (
 SELECT o.customer_id,o.order_id,o.created_ist_clean,o.city_clean_final,o.is_night,
   o.gmv_num,o.discount_num,o.delivery_fee_num,
   0.22*(o.gmv_num-o.discount_num)+o.delivery_fee_num-try_cast(c.rider_cost_per_order AS DOUBLE)-7.0 AS contribution
 FROM orders_clean o JOIN raw_cost_rider_by_hour c ON try_cast(c.hour AS INTEGER)=o.hour_clean
 WHERE o.since_launch),
refund AS (
 SELECT base_order_id,sum(gmv_num) refunded_gmv FROM refunds_clean GROUP BY 1),
weekly AS (
 SELECT customer_id,CAST(floor(date_diff('day',DATE '2026-09-28',CAST(created_ist_clean AS DATE))/7.0)+1 AS INTEGER) week_no,
   count(*) FILTER(WHERE is_night) night_orders,
   sum(contribution) FILTER(WHERE is_night) night_margin,
   count(*) FILTER(WHERE NOT is_night) day_orders
 FROM launch_orders WHERE created_ist_clean<TIMESTAMP '2026-11-23 00:00:00'
 GROUP BY 1,2),
user_launch AS (
 SELECT customer_id,count(*) FILTER(WHERE is_night) night_orders,
   sum(contribution) FILTER(WHERE is_night) night_margin,
   count(*) FILTER(WHERE NOT is_night) day_orders,
   avg(gmv_num) FILTER(WHERE is_night) night_aov
 FROM launch_orders GROUP BY 1),
base AS (
 SELECT a.customer_id,a.experiment_group,coalesce(c.city,'UNKNOWN') city,
   coalesce(pre.pre_orders,0)::DOUBLE pre_orders,
   coalesce(u.night_orders,0)::DOUBLE night_orders,
   coalesce(u.night_margin,0)::DOUBLE night_margin,
   coalesce(u.day_orders,0)::DOUBLE day_orders,
   coalesce(u.night_aov,0)::DOUBLE night_aov
 FROM raw_experiment_assignment a LEFT JOIN raw_customers c USING(customer_id)
 LEFT JOIN pre USING(customer_id) LEFT JOIN user_launch u USING(customer_id))
SELECT b.*,w.week_no,coalesce(w.night_orders,0)::DOUBLE week_night_orders,
 coalesce(w.night_margin,0)::DOUBLE week_night_margin,
 coalesce(w.day_orders,0)::DOUBLE week_day_orders
FROM base b LEFT JOIN weekly w USING(customer_id)"""
print('USER PANEL SQL:\n'+panel_sql)
weekly_panel=con.execute(panel_sql).fetchdf()
panel=weekly_panel.drop_duplicates('customer_id').copy()
fees=con.execute("""SELECT a.experiment_group,array_agg(DISTINCT o.delivery_fee_num ORDER BY o.delivery_fee_num) fee_values
 FROM raw_experiment_assignment a JOIN orders_clean o USING(customer_id)
 WHERE o.since_launch AND o.is_night GROUP BY 1 ORDER BY 1""").fetchdf()
print('FEE SQL: distinct actual night delivery fees by assigned group, from delivered since-launch night orders.')
con.close()

# Groups and estimation helpers.
groups={g:panel[panel.experiment_group==g].copy() for g in sorted(panel.experiment_group.unique())}
t=groups['free_delivery']; c=groups['control']
def ci_mean(x):
 x=np.asarray(x,float); m=x.mean(); se=x.std(ddof=1)/np.sqrt(len(x)); return float(m),float(m-1.96*se),float(m+1.96*se),float(se)
def diff(x,y):
 x=np.asarray(x,float); y=np.asarray(y,float); d=x.mean()-y.mean(); se=np.sqrt(x.var(ddof=1)/len(x)+y.var(ddof=1)/len(y)); return float(d),float(d-1.96*se),float(d+1.96*se),float(2*stats.norm.sf(abs(d/se))) if se else 1.0
def prop(x):
 x=np.asarray(x,float); p=x.mean(); se=np.sqrt(p*(1-p)/len(x)); return float(p),float(p-1.96*se),float(p+1.96*se)
def bootstrap_ratio(x,y):
 vals=[]
 x=np.asarray(x,float);y=np.asarray(y,float)
 for _ in range(NBOOT):
  a=rng.choice(x,len(x),True).mean();b=rng.choice(y,len(y),True).mean()
  if b: vals.append(100*(a/b-1))
 return tuple(np.percentile(vals,[2.5,97.5]).tolist())
def holm(pvals):
 p=np.asarray(pvals,float); order=np.argsort(p); adj=np.empty(len(p)); running=0
 for rank,idx in enumerate(order): running=max(running,(len(p)-rank)*p[idx]);adj[idx]=min(1,running)
 return adj

group_n=panel.groupby('experiment_group').size().to_dict()
fee_text='; '.join(f"{r.experiment_group}: {r.fee_values}" for r in fees.itertuples())
print(f"Assigned users={len(panel)}; fee values: {fee_text}")
lines=['# Experiment Part 2','',f"Assigned user panel: {len(panel):,} rows, including zeros. Treatment is free_delivery; control is control.",'']
lines += ['## 1. Margin by assigned user','',f"Distinct night delivery fees: {fee_text}",'']
margin_diff=diff(t.night_margin,c.night_margin)
lines.append(f"Night contribution margin per assigned user (free minus control): {margin_diff[0]:.6f}; 95% CI [{margin_diff[1]:.6f}, {margin_diff[2]:.6f}]; p={margin_diff[3]:.8g}; per 1,000 assigned users={margin_diff[0]*1000:.2f}.")
lines.append('Code: per user sum of night-order contribution = 0.22*(GMV-discount)+delivery_fee-rider cost-7; Welch delta interval and normal test on user-level sums.')

lines += ['', '## 2. Frequency versus conversion','']
for name,g in [('free_delivery',t),('control',c)]:
 ordering=g[g.night_orders>0].night_orders.to_numpy(); repeat=(ordering>=2).astype(float)
 m=ordering.mean() if len(ordering) else 0; mci=ci_mean(ordering) if len(ordering) else (0,0,0,0); pp=prop(repeat) if len(repeat) else (0,0,0)
 lines.append(f"{name}: orders per night-ordering user={m:.6f} (95% CI [{mci[1]:.6f},{mci[2]:.6f}]); Q8 repeat={pp[0]:.6%} (95% CI [{pp[1]:.6%},{pp[2]:.6%}]); repeat numerator/denominator={int(repeat.sum())}/{len(repeat)}.")

lines += ['', '## 3. Novelty by week since launch','', 'Lift is ratio of weekly night orders per all assigned users; CIs use independent user bootstrap within group.','']
weekly=[]
for week in range(1,9):
 vals={}
 for g in groups:
  active=weekly_panel.loc[(weekly_panel.experiment_group==g)&(weekly_panel.week_no==week),'week_night_orders'].to_numpy()
  vals[g]=np.concatenate([active,np.zeros(max(0,group_n[g]-len(active)))])
 mf=vals['free_delivery'].mean();mc=vals['control'].mean();lift=100*(mf/mc-1) if mc else np.nan
 lci=bootstrap_ratio(vals['free_delivery'],vals['control']) if mc else (np.nan,np.nan)
 md=diff(vals['free_delivery'],vals['control'])
 weekly.append((week,mf,mc,lift,*lci,md[0]))
 lines.append(f"Week {week}: free={mf:.6f}, control={mc:.6f}, lift={lift:.4f}% (95% CI [{lci[0]:.4f}%,{lci[1]:.4f}%]), night margin/user difference={(weekly_panel.loc[(weekly_panel.experiment_group=='free_delivery')&(weekly_panel.week_no==week),'week_night_margin'].sum()/group_n['free_delivery'])-(weekly_panel.loc[(weekly_panel.experiment_group=='control')&(weekly_panel.week_no==week),'week_night_margin'].sum()/group_n['control']):.6f}.")
trend_x=[];trend_y=[]
for g in ['free_delivery','control']:
 for row in weekly:
  trend_x.append((g=='free_delivery')*row[0]);trend_y.append(row[1] if g=='free_delivery' else row[2])
X=np.column_stack([np.ones(len(trend_x)),[g=='free_delivery' for g in ['free_delivery']*8+['control']*8],np.tile(np.arange(1,9),2),trend_x])
# OLS interaction coefficient, conventional covariance for the week-by-treatment trend.
y=np.asarray([r[1] for r in weekly]+[r[2] for r in weekly]); beta=np.linalg.lstsq(X,y,rcond=None)[0];res=y-X@beta;cov=np.linalg.inv(X.T@X)*(res@res)/(len(y)-X.shape[1]);se=np.sqrt(cov[3,3]);trend_ci=(beta[3]-1.96*se,beta[3]+1.96*se);trend_p=2*stats.t.sf(abs(beta[3]/se),df=len(y)-X.shape[1])
lines.append(f"Linear treatment-by-week slope on weekly per-assigned-user night orders: {beta[3]:.8f}/week (95% CI [{trend_ci[0]:.8f},{trend_ci[1]:.8f}]), p={trend_p:.8g}. Code: OLS interaction of treatment x week on group weekly means (descriptive; only 16 group-week cells).")
first=np.mean([r[3] for r in weekly[:2]]);last=np.mean([r[3] for r in weekly[6:]])
lines.append(f"Mean lift weeks 1-2={first:.4f}%; weeks 7-8={last:.4f}%; lift decay is assessed descriptively from these averages and the interaction slope.")

lines += ['', '## 4. Pre-launch adjustment','']
raw=diff(t.night_orders,c.night_orders)
lines.append(f"Raw night-order difference per assigned user (free-control)={raw[0]:.8f}, 95% CI [{raw[1]:.8f},{raw[2]:.8f}], p={raw[3]:.8g}.")
# CUPED with pooled theta using pre-launch assigned-user orders as covariate.
theta=np.cov(panel.night_orders,panel.pre_orders,ddof=1)[0,1]/np.var(panel.pre_orders,ddof=1) if np.var(panel.pre_orders,ddof=1)>0 else 0
panel['cuped']=panel.night_orders-theta*(panel.pre_orders-panel.pre_orders.mean())
cup=diff(panel.loc[panel.experiment_group=='free_delivery','cuped'],panel.loc[panel.experiment_group=='control','cuped'])
lines.append(f"CUPED theta={theta:.8f}; adjusted difference={cup[0]:.8f}, 95% CI [{cup[1]:.8f},{cup[2]:.8f}], p={cup[3]:.8g}; adjustment vs raw={cup[0]-raw[0]:.8f}.")
# OLS with HC1 sandwich robust standard errors, implemented in numpy.
Y=panel.night_orders.to_numpy();T=(panel.experiment_group.to_numpy()=='free_delivery').astype(float);P=panel.pre_orders.to_numpy();X=np.column_stack([np.ones(len(Y)),T,P]);inv=np.linalg.inv(X.T@X);b=inv@X.T@Y;res=Y-X@b;meat=X.T@((res[:,None]**2)*X);hc1=inv@meat@inv*(len(Y)/(len(Y)-X.shape[1]));rse=np.sqrt(np.diag(hc1));tp=b[1]/rse[1];rp=2*stats.norm.sf(abs(tp))
lines.append(f"OLS night_orders ~ treatment + pre-launch orders, HC1 robust SE: treatment={b[1]:.8f}, SE={rse[1]:.8f}, 95% CI [{b[1]-1.96*rse[1]:.8f},{b[1]+1.96*rse[1]:.8f}], p={rp:.8g}.")
pre_t=t.pre_orders.to_numpy();pre_c=c.pre_orders.to_numpy();pre_d=diff(pre_t,pre_c);share_t=(pre_t>0).astype(float);share_c=(pre_c>0).astype(float);pre_share=diff(share_t,share_c)
lines.append(f"Pre-launch balance: orders/user free={pre_t.mean():.6f}, control={pre_c.mean():.6f}, difference={pre_d[0]:.6f} (p={pre_d[3]:.8g}); share with any order free={share_t.mean():.6%}, control={share_c.mean():.6%}, difference={pre_share[0]:.6%} (p={pre_share[3]:.8g}). Interpretation: imbalance can affect raw estimates; CUPED/adjusted estimates condition on prior activity. It does not remove unmeasured differences.")

lines += ['', '## 5. City effects and Holm correction','']
city_rows=[]; p_lift=[]; p_margin=[]
for city in sorted(panel.city.unique()):
 a=panel[(panel.city==city)&(panel.experiment_group=='free_delivery')];bdf=panel[(panel.city==city)&(panel.experiment_group=='control')]
 if not len(a) or not len(bdf): continue
 dd=diff(a.night_orders,bdf.night_orders); lift=100*(a.night_orders.mean()/bdf.night_orders.mean()-1) if bdf.night_orders.mean() else np.nan;lci=bootstrap_ratio(a.night_orders,bdf.night_orders) if bdf.night_orders.mean() else (np.nan,np.nan)
 md=diff(a.night_margin,bdf.night_margin)
 city_rows.append((city,lift,lci[0],lci[1],dd[3],md[0],md[1],md[2],md[3]))
 p_lift.append(dd[3]);p_margin.append(md[3])
adj_lift=holm(p_lift);adj_margin=holm(p_margin)
for i,row in enumerate(city_rows):
 city,lift,lo,hi,pv,md,ml,mh,mp=row
 lines.append(f"{city}: Q12 lift={lift:.4f}% (95% bootstrap CI [{lo:.4f}%,{hi:.4f}%]), p={pv:.8g}, Holm p={adj_lift[i]:.8g}; margin/user difference={md:.6f} (95% CI [{ml:.6f},{mh:.6f}]), p={mp:.8g}, Holm p={adj_margin[i]:.8g}.")
lines.append("Holm adjustment controls family-wise error across the four city comparisons; city estimates are exploratory and less precise than the pooled estimate.")

lines += ['', '## 6. Scale-up scenario (extrapolation)','']
fixed=2060800.0
for group,g in groups.items():
 before=g.night_margin.mean()*len(panel); after=before-fixed
 lines.append(f"All-assigned users at {group} per-user night margin: estimated variable margin={before:.2f}; less fixed store cost {fixed:.2f} gives total night margin={after:.2f}. Extrapolation assumes observed per-user means scale linearly to all assigned users.")

lines += ['', '## 7. Bonus: day orders by night-user status (correlational)','']
night_users=set(panel.loc[panel.night_orders>0,'customer_id']);panel['had_night']=panel.customer_id.isin(night_users)
for status,g in panel.groupby('had_night'):
 lines.append(f"Since launch day orders/user: had night order={status}, mean={g.day_orders.mean():.6f}, users={len(g):,}.")
lines.append("This is correlational and subject to selection: users who choose night delivery may differ in underlying demand.")

lines += ['', '## 8. Plain-English summary','']
# Six explicit lines; values are derived above.
lines.append(f"1. The free-delivery group changes night orders per assigned user by {raw[0]:.6f} versus control (95% CI {raw[1]:.6f} to {raw[2]:.6f}).")
lines.append(f"2. Week 1-2 average lift is {first:.3f}% and week 7-8 is {last:.3f}%; the weekly interaction slope is {beta[3]:.8f} orders per user per week.")
lines.append(f"3. CUPED changes the raw difference by {cup[0]-raw[0]:.8f}; regression treatment effect is {b[1]:.8f}.")
lines.append(f"4. Variable night margin per assigned user differs by {t.night_margin.mean()-c.night_margin.mean():.4f} (free minus control), before fixed store cost.")
lines.append("5. Statistical intervals quantify sampling uncertainty under the analysis model; extrapolation adds assumptions about scale and unchanged behavior.")
lines.append("6. The main ways this could be wrong are treatment noncompliance, timestamp/order linkage errors, model assumptions, or chance imbalance in user demand.")

report='\n'.join(lines)+'\n'
OUT.write_text(report,encoding='utf-8')
print(report)
print(f"Wrote {OUT.name}")
print("DONE")
