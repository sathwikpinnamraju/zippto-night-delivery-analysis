from pathlib import Path
import duckdb
import pandas as pd
import numpy as np
from scipy import stats
from time import perf_counter

START=perf_counter()
def progress(label):
 print(f"[{perf_counter()-START:7.1f}s] {label}",flush=True)

ROOT=Path(__file__).resolve().parent
DB=ROOT/'clean.duckdb'
OUT=ROOT/'experiment_part3.md'
LAUNCH='2026-09-28'
PRE_START='2026-08-03'
BOOT=4000
rng=np.random.default_rng(40291)
con=duckdb.connect(str(DB),read_only=True)

required={
 'orders_clean':{'customer_id','order_id','created_ist_clean','since_launch','is_night','gmv_num','discount_num','delivery_fee_num','delivered_minutes_num','promised_minutes_num','hour_clean','city_clean_final'},
 'orders_dedup_not_test':{'customer_id','status','created_ist','gmv_num'},
 'raw_experiment_assignment':{'customer_id','experiment_group'},
 'raw_customers':{'customer_id','city','signup_date'},
 'raw_cost_rider_by_hour':{'hour','rider_cost_per_order'},
}
catalog=con.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='main'").fetchdf()
for t,cols in required.items():
 have=set(catalog.loc[catalog.table_name==t,'column_name'])
 if cols-have: raise RuntimeError(f'{t} missing {sorted(cols-have)}')

# One row for every randomized user. Pre-period starts at the order-data start date.
user_sql="""WITH pre AS (
 SELECT customer_id,count(*) pre_orders,avg(gmv_num) pre_aov,
  count(*) FILTER(WHERE extract(hour FROM created_ist)<5)::DOUBLE/count(*) pre_early_share
 FROM orders_dedup_not_test WHERE status='DELIVERED'
   AND created_ist>=TIMESTAMP '2026-08-03 00:00:00' AND created_ist<TIMESTAMP '2026-09-28 00:00:00'
 GROUP BY 1),
post AS (SELECT customer_id,count(*) FILTER(WHERE is_night) night_orders,
 count(*) FILTER(WHERE NOT is_night) day_orders,avg(gmv_num) FILTER(WHERE is_night) night_aov,
 avg(discount_num) FILTER(WHERE is_night) night_discount,
 count(*) FILTER(WHERE is_night AND delivered_minutes_num<=promised_minutes_num) night_ontime,
 avg(delivered_minutes_num) FILTER(WHERE is_night) night_delivery_minutes
 FROM orders_clean WHERE since_launch GROUP BY 1)
SELECT a.customer_id,a.experiment_group,coalesce(c.city,'UNKNOWN') city,
 try_cast(c.signup_date AS DATE) signup_date,
 coalesce(p.pre_orders,0)::DOUBLE pre_orders,coalesce(p.pre_aov,0)::DOUBLE pre_aov,
 coalesce(p.pre_early_share,0)::DOUBLE pre_early_share,
 coalesce(q.night_orders,0)::DOUBLE night_orders,coalesce(q.day_orders,0)::DOUBLE day_orders,
 coalesce(q.night_aov,0)::DOUBLE night_aov,coalesce(q.night_discount,0)::DOUBLE night_discount,
 coalesce(q.night_ontime,0)::DOUBLE night_ontime,coalesce(q.night_delivery_minutes,0)::DOUBLE night_delivery_minutes,
 CASE WHEN coalesce(p.pre_orders,0)>0 THEN 1 ELSE 0 END::DOUBLE pre_ordered
FROM raw_experiment_assignment a LEFT JOIN raw_customers c USING(customer_id)
LEFT JOIN pre p USING(customer_id) LEFT JOIN post q USING(customer_id)"""
progress('Building assigned-user panel')
print('USER-LEVEL PANEL SQL:\n'+user_sql,flush=True)
u=con.execute(user_sql).fetchdf()

weekly_sql="""WITH weeks AS (SELECT unnest(generate_series(1,8))::INTEGER week_no),
counts AS (SELECT customer_id,
 CAST(floor(date_diff('day',DATE '2026-09-28',CAST(created_ist_clean AS DATE))/7.0)+1 AS INTEGER) week_no,
 count(*) FILTER(WHERE is_night) night_orders,count(*) FILTER(WHERE NOT is_night) day_orders
 FROM orders_clean WHERE since_launch AND created_ist_clean<TIMESTAMP '2026-11-23 00:00:00' GROUP BY 1,2)
SELECT a.customer_id,a.experiment_group,w.week_no,coalesce(c.night_orders,0) night_orders,
 coalesce(c.day_orders,0) day_orders FROM raw_experiment_assignment a CROSS JOIN weeks w
 LEFT JOIN counts c ON c.customer_id=a.customer_id AND c.week_no=w.week_no"""
progress('Building weekly panel')
print('WEEKLY ZERO-FILLED PANEL SQL:\n'+weekly_sql,flush=True)
w=con.execute(weekly_sql).fetchdf()

# Supporting grouped diagnostics.
city_groups=con.execute("SELECT c.city,a.experiment_group,count(*) users FROM raw_experiment_assignment a LEFT JOIN raw_customers c USING(customer_id) GROUP BY 1,2 ORDER BY 1,2").fetchdf()
pre_orders=con.execute("""SELECT c.city,a.experiment_group,count(*) FILTER(WHERE o.order_id IS NOT NULL)::DOUBLE/count(*) pre_orders_per_user,
 count(*) FILTER(WHERE o.order_id IS NOT NULL) ordering_users,count(*) assigned_users
 FROM raw_experiment_assignment a LEFT JOIN raw_customers c USING(customer_id)
 LEFT JOIN orders_dedup_not_test o ON o.customer_id=a.customer_id AND o.status='DELIVERED'
 AND o.created_ist>=TIMESTAMP '2026-08-03' AND o.created_ist<TIMESTAMP '2026-09-28'
 GROUP BY 1,2 ORDER BY 1,2""").fetchdf()
# Above count join can multiply per-user order count; recompute from per-user SQL.
pre_orders=con.execute("""WITH p AS (SELECT a.customer_id,a.experiment_group,c.city,count(o.order_id) n
 FROM raw_experiment_assignment a LEFT JOIN raw_customers c USING(customer_id)
 LEFT JOIN orders_dedup_not_test o ON o.customer_id=a.customer_id AND o.status='DELIVERED'
 AND o.created_ist>=TIMESTAMP '2026-08-03' AND o.created_ist<TIMESTAMP '2026-09-28'
 GROUP BY 1,2,3)
 SELECT city,experiment_group,avg(n) pre_orders_per_user,count(*) FILTER(WHERE n>0) ordering_users,count(*) assigned_users
 FROM p GROUP BY 1,2 ORDER BY 1,2""").fetchdf()

con.close()
if u.customer_id.nunique()!=len(u): raise RuntimeError('Expected one record per assigned user')

# Statistical helpers.
def mean_diff(x,y):
 x=np.asarray(x,float);y=np.asarray(y,float);d=x.mean()-y.mean()
 se=np.sqrt(x.var(ddof=1)/len(x)+y.var(ddof=1)/len(y))
 return d,d-1.96*se,d+1.96*se,float(2*stats.norm.sf(abs(d/se))) if se else 1.0
def prop_test(x,y):
 x=np.asarray(x,float);y=np.asarray(y,float);p1=x.mean();p0=y.mean();d=p1-p0
 se=np.sqrt(p1*(1-p1)/len(x)+p0*(1-p0)/len(y))
 pooled=(x.sum()+y.sum())/(len(x)+len(y));sep=np.sqrt(pooled*(1-pooled)*(1/len(x)+1/len(y)))
 z=d/sep if sep else 0
 return d,d-1.96*se,d+1.96*se,z,float(2*stats.norm.sf(abs(z)))
def clustered_ols(X,y,clusters):
 X=np.asarray(X,float);y=np.asarray(y,float);clusters=np.asarray(clusters)
 inv=np.linalg.inv(X.T@X);beta=inv@X.T@y;res=y-X@beta
 meat=np.zeros((X.shape[1],X.shape[1]))
 for cl in np.unique(clusters):
  ix=clusters==cl; score=X[ix].T@res[ix];meat+=np.outer(score,score)
 G=len(np.unique(clusters));N=len(y);K=X.shape[1]
 cov=inv@meat@inv*(G/(G-1))*((N-1)/(N-K));se=np.sqrt(np.diag(cov))
 return beta,se,cov

groups={g:u[u.experiment_group==g].copy() for g in sorted(u.experiment_group.unique())}
t=groups['free_delivery'];c=groups['control']
report=['# Experiment Part 3','',f'Assigned users: {len(u):,}, with zero-order users included.','']
def emit(title,code,result):
 print(f"\n## {title}\nCode:\n{code}\nResult:\n{result}",flush=True)
 report.extend([f'## {title}','','Code / query:','```python',code,'```','','Result:',str(result),''])

# 1. Order-level AOV, cluster-bootstrap users as sampling units.
progress('Calculating AOV bootstrap and order-level discount')
aov_sql="SELECT customer_id,gmv_num,discount_num FROM orders_clean WHERE since_launch AND is_night"
night_orders=con.execute(aov_sql).fetchdf() if False else None
# Reopen read-only briefly for the order-level table query.
con=duckdb.connect(str(DB),read_only=True)
night_orders=con.execute(aov_sql).fetchdf();con.close()
order_group=night_orders.merge(u[['customer_id','experiment_group']],on='customer_id',how='inner')
means={g:order_group.loc[order_group.experiment_group==g,'gmv_num'].mean() for g in groups}
by_user={g:order_group[order_group.experiment_group==g].groupby('customer_id').gmv_num.apply(list).to_dict() for g in groups}
boot=[]
for _ in range(BOOT):
 vals={}
 for g in groups:
  ids=list(by_user[g]);draw=rng.choice(ids,len(ids),replace=True)
  vals[g]=np.mean([v for cid in draw for v in by_user[g][cid]])
 boot.append(vals['free_delivery']-vals['control'])
boot_ci=np.percentile(boot,[2.5,97.5]);obs=means['free_delivery']-means['control'];p_boot=2*min(np.mean(np.array(boot)<=0),np.mean(np.array(boot)>=0));welch=stats.ttest_ind(order_group.loc[order_group.experiment_group=='free_delivery','gmv_num'],order_group.loc[order_group.experiment_group=='control','gmv_num'],equal_var=False)
code='''orders = orders_clean.query("since_launch and is_night").merge(assignment); bootstrap users with replacement within group, retaining each sampled user\'s orders; compare order-level AOV. Welch t-test treats orders as independent.'''
order_discount=order_group.groupby('experiment_group').discount_num.agg(['sum','count'])
order_discount['discount_per_order']=order_discount['sum']/order_discount['count']
res=f"free AOV={means['free_delivery']:.4f}; control AOV={means['control']:.4f}; difference={obs:.4f}; customer-bootstrap 95% CI [{boot_ci[0]:.4f},{boot_ci[1]:.4f}], bootstrap p={p_boot:.8g}; Welch t={welch.statistic:.5f}, p={welch.pvalue:.8g}. Order-level mean night discount/order: free={order_discount.loc['free_delivery','discount_per_order']:.4f}; control={order_discount.loc['control','discount_per_order']:.4f}."
emit('1. Night AOV and discount',aov_sql+'\n'+code,res)

# 2. Balance.
progress('Running randomisation balance checks')
obs_city=city_groups.pivot(index='city',columns='experiment_group',values='users').fillna(0)
chi=stats.chi2_contingency(obs_city.to_numpy())
code='''city x group counts = crosstab(assigned users by customer city and experiment group); scipy.stats.chi2_contingency(table)'''
emit('2. Assigned group sizes by city and city x group chi-square',code,f"\n{obs_city.to_string()}\nchi-square={chi.statistic:.6f}, df={chi.dof}, p={chi.pvalue:.8g}")
signup=u.groupby('experiment_group').agg(users=('customer_id','count'),mean_signup=('signup_date','mean'))
prej=u.assign(prelaunch=(u.signup_date<pd.Timestamp('2026-06-01')).astype(int)).groupby('experiment_group').prelaunch.mean()
emit('Average signup date and share signed up before 2026-06-01',"pandas groupby mean(signup_date); mean(signup_date < 2026-06-01)",f"\n{signup.to_string()}\nshare before cutoff:\n{prej.to_string()}")
emit('Pre-launch orders per user by city x group',"SQL: per-user pre-launch order counts, then average by city and group",pre_orders.to_string(index=False))

# City-specific pre-launch share tests + Holm adjustment.
share_sql="""WITH p AS (SELECT a.customer_id,a.experiment_group,c.city,count(o.order_id) n
 FROM raw_experiment_assignment a LEFT JOIN raw_customers c USING(customer_id)
 LEFT JOIN orders_dedup_not_test o ON o.customer_id=a.customer_id AND o.status='DELIVERED'
 AND o.created_ist>=TIMESTAMP '2026-08-03' AND o.created_ist<TIMESTAMP '2026-09-28' GROUP BY 1,2,3)
 SELECT city,experiment_group,count(*) users,count(*) FILTER(WHERE n>0) ordered_users FROM p GROUP BY 1,2 ORDER BY 1,2"""
con=duckdb.connect(str(DB),read_only=True);sh=con.execute(share_sql).fetchdf();con.close()
citytests=[]
for city,gdf in sh.groupby('city'):
 f=gdf[gdf.experiment_group=='free_delivery'].iloc[0];ctrl=gdf[gdf.experiment_group=='control'].iloc[0]
 d,lo,hi,z,pv=prop_test(np.r_[np.ones(int(f.ordered_users)),np.zeros(int(f.users-f.ordered_users))],np.r_[np.ones(int(ctrl.ordered_users)),np.zeros(int(ctrl.users-ctrl.ordered_users))])
 citytests.append([city,f.ordered_users/f.users,ctrl.ordered_users/ctrl.users,d,lo,hi,pv])
ps=np.array([r[-1] for r in citytests]);order=np.argsort(ps);adj=np.empty(len(ps));running=0
for rank,idx in enumerate(order):running=max(running,(len(ps)-rank)*ps[idx]);adj[idx]=min(1,running)
ct=pd.DataFrame(citytests,columns=['city','free_share','control_share','difference','ci_low','ci_high','p']);ct['holm_p']=adj
emit('Pre-launch share ordered by group x city, Holm p-values',share_sql,ct.to_string(index=False))
cmh_num=0.0;cmh_var=0.0
for city,gdf in sh.groupby('city'):
 f=gdf[gdf.experiment_group=='free_delivery'].iloc[0];ctrl=gdf[gdf.experiment_group=='control'].iloc[0]
 a=float(f.ordered_users);b0=float(f.users-f.ordered_users);c0=float(ctrl.ordered_users);d0=float(ctrl.users-ctrl.ordered_users)
 n=a+b0+c0+d0;r1=a+b0;r0=c0+d0;col1=a+c0;col0=b0+d0
 cmh_num+=a-r1*col1/n
 cmh_var+=(r1*r0*col1*col0)/(n*n*(n-1)) if n>1 else 0.0
cmh_stat=cmh_num**2/cmh_var if cmh_var else 0.0;cmh_p=float(stats.chi2.sf(cmh_stat,1))
cmh_verdict=('statistically detectable after city stratification, though not proof assignment failed' if cmh_p<.05 else 'compatible with chance after city stratification')
emit('Overall pre-launch ordered-share test stratified by city',share_sql,f'Cochran-Mantel-Haenszel test: chi-square={cmh_stat:.6f}, df=1, p={cmh_p:.8g}. The difference is {cmh_verdict}.')
pre_share=(u.groupby('experiment_group').pre_ordered.mean()*100)
pre_orders_avg=u.groupby('experiment_group').pre_orders.mean()
pre_aov=u.groupby('experiment_group').pre_aov.mean()
pre_early=u.groupby('experiment_group').pre_early_share.mean()*100
emit('Pre-launch orders/user, AOV, early-hour share and ordered share',"SQL: user-level pre-period metrics; aggregate by assigned group",f"orders/user:\n{pre_orders_avg.to_string()}\npre-launch AOV:\n{pre_aov.to_string()}\nshare ordered (%):\n{pre_share.to_string()}\nshare of pre-launch orders placed 00:00-04:59 (%):\n{pre_early.to_string()}")
con=duckdb.connect(str(DB),read_only=True)
pre_aov_orders=con.execute("SELECT customer_id,gmv_num FROM orders_dedup_not_test WHERE status='DELIVERED' AND created_ist>=TIMESTAMP '2026-08-03' AND created_ist<TIMESTAMP '2026-09-28'").fetchdf();con.close()
pre_aov_orders=pre_aov_orders.merge(u[['customer_id','experiment_group']],on='customer_id',how='inner')
pre_aov_free=pre_aov_orders.loc[pre_aov_orders.experiment_group=='free_delivery','gmv_num'].to_numpy(float)
pre_aov_control=pre_aov_orders.loc[pre_aov_orders.experiment_group=='control','gmv_num'].to_numpy(float)
pre_aov_test=stats.ttest_ind(pre_aov_free,pre_aov_control,equal_var=False)
pre_aov_diff=pre_aov_free.mean()-pre_aov_control.mean()
emit('Pre-launch order-level AOV test',"Welch t-test on delivered pre-launch order GMV, grouped by assigned users",f"free={pre_aov_free.mean():.4f}; control={pre_aov_control.mean():.4f}; difference={pre_aov_diff:.4f}; t={pre_aov_test.statistic:.6f}; p={pre_aov_test.pvalue:.8g}.")
lines=f'Pre-launch ordered-share difference: city-stratified CMH p={cmh_p:.5g}; it is {cmh_verdict}. A significant p-value flags measured imbalance but is not proof that randomisation failed.'
report.append(lines)

# 3. Regression with robust HC1 SE and subgroup effects.
progress('Fitting adjusted and subgroup effects')
city_d=pd.get_dummies(u.city,drop_first=True,dtype=float)
T=(u.experiment_group=='free_delivery').astype(float).to_numpy();X=np.column_stack([np.ones(len(u)),T,u.pre_ordered,u.pre_orders,u.pre_aov,city_d.to_numpy()]);y=u.night_orders.to_numpy()
b,se,_=clustered_ols(X,y,u.customer_id.to_numpy());df=len(u)-X.shape[1];crit=stats.t.ppf(.975,df)
reg=f"SELECT/OLS code: design columns intercept, treatment, pre_ordered, pre_orders, pre_aov, city dummies; HC1 sandwich covariance. Treatment estimate={b[1]:.8f}, SE={se[1]:.8f}, 95% CI [{b[1]-crit*se[1]:.8f},{b[1]+crit*se[1]:.8f}], p={2*stats.t.sf(abs(b[1]/se[1]),df):.8g}. Raw comparison=0.09658; earlier CUPED=0.09660; adjusted minus raw={b[1]-0.09658:.8f}."
emit('3. Adjusted post-launch night orders effect',"numpy OLS with pre_ordered, pre_orders, pre-AOV and city indicators; HC1 robust covariance",reg)
for val in (0,1):
 sub=u[u.pre_ordered==val];sgf=sub[sub.experiment_group=='free_delivery'].night_orders;sgc=sub[sub.experiment_group=='control'].night_orders
 sd=mean_diff(sgf,sgc)
 emit(f'Adjusted-effect subgroup: pre_ordered={val}',"Within subgroup, free minus control night orders/user; delta-method CI",f"free={sgf.mean():.8f}; control={sgc.mean():.8f}; difference={sd[0]:.8f}; 95% CI [{sd[1]:.8f},{sd[2]:.8f}], p={sd[3]:.8g}; users={len(sub):,}.")

# 4. All delivered orders/user.
diff_total=mean_diff(t.night_orders+t.day_orders,c.night_orders+c.day_orders)
day_diff=mean_diff(t.day_orders,c.day_orders);night_diff=mean_diff(t.night_orders,c.night_orders)
emit('4. Total delivered orders per assigned user',"post CTE filters night and day separately; group differences use delta-method CI",f"free total={(t.night_orders+t.day_orders).mean():.8f}; control total={(c.night_orders+c.day_orders).mean():.8f}; total difference={diff_total[0]:.8f}, 95% CI [{diff_total[1]:.8f},{diff_total[2]:.8f}], p={diff_total[3]:.8g}.\nDay-only difference free-control={day_diff[0]:.8f}, 95% CI [{day_diff[1]:.8f},{day_diff[2]:.8f}], p={day_diff[3]:.8g}.\nNight-only difference free-control={night_diff[0]:.8f}, 95% CI [{night_diff[1]:.8f},{night_diff[2]:.8f}], p={night_diff[3]:.8g}. Day plus night differences equal total difference: {day_diff[0]+night_diff[0]:.8f}.")

# 5. Weekly model, customer-clustered sandwich. 42k*8 panel contains zeros.
progress('Fitting weekly clustered regression and novelty comparison')
wp=w.merge(u[['customer_id','city']],on='customer_id',how='left')
tr=(wp.experiment_group=='free_delivery').astype(float).to_numpy();wk=wp.week_no.to_numpy(float);wk0=wk-wk.mean();inter=tr*wk0
wd=pd.get_dummies(wp.week_no.astype(int),drop_first=True,dtype=float).to_numpy()
Xw=np.column_stack([np.ones(len(wp)),tr,inter,wd]);bw,sew,_=clustered_ols(Xw,wp.night_orders.to_numpy(float),wp.customer_id.to_numpy())
weekly_result=f"panel rows={len(wp):,}; treatment-by-week slope={bw[2]:.8f}, customer-clustered SE={sew[2]:.8f}, 95% CI [{bw[2]-1.96*sew[2]:.8f},{bw[2]+1.96*sew[2]:.8f}], p={2*stats.norm.sf(abs(bw[2]/sew[2])):.8g}. Model includes treatment, treatment x week, and week fixed effects."
emit('5. Weekly panel clustered regression',weekly_sql,weekly_result)
weekly_diff=wp.pivot_table(index=['customer_id','experiment_group'],columns='week_no',values='night_orders',aggfunc='sum',fill_value=0).reset_index()
weekly_diff['early']=weekly_diff[[1,2]].mean(axis=1);weekly_diff['late']=weekly_diff[[7,8]].mean(axis=1)
user_change=weekly_diff.assign(change=weekly_diff.late-weekly_diff.early)
xx=user_change[user_change.experiment_group=='free_delivery'].change.to_numpy();yy=user_change[user_change.experiment_group=='control'].change.to_numpy();obsdiff=xx.mean()-yy.mean()
boots=[]
for _ in range(BOOT): boots.append(rng.choice(xx,len(xx),True).mean()-rng.choice(yy,len(yy),True).mean())
ci=np.percentile(boots,[2.5,97.5])
emit('Weeks 1-2 vs weeks 7-8 lift fade',"Per-user early=(weeks 1 and 2 mean), late=(weeks 7 and 8 mean); bootstrap users within group",f"difference-in-changes free-control={obsdiff:.8f} orders/user/week; bootstrap 95% CI [{ci[0]:.8f},{ci[1]:.8f}]. Negative means relative lift fades.")

# 6. Cancellation and service.
progress('Calculating cancellation and service results')
con=duckdb.connect(str(DB),read_only=True)
cancel=con.execute("""WITH p AS (SELECT a.experiment_group,o.status FROM orders_dedup_not_test o JOIN raw_experiment_assignment a USING(customer_id)
 WHERE o.created_ist>=TIMESTAMP '2026-09-28' AND extract(hour FROM o.created_ist)<4 AND o.status IN ('CANCELLED','DELIVERED'))
 SELECT experiment_group,count(*) FILTER(WHERE status='CANCELLED') cancelled,count(*) FILTER(WHERE status='DELIVERED') delivered FROM p GROUP BY 1""").fetchdf();con.close()
fc=cancel[cancel.experiment_group=='free_delivery'].iloc[0];cc=cancel[cancel.experiment_group=='control'].iloc[0]
x=np.r_[np.ones(int(fc.cancelled)),np.zeros(int(fc.delivered))];y2=np.r_[np.ones(int(cc.cancelled)),np.zeros(int(cc.delivered))];cd=prop_test(x,y2)
emit('6. Night cancellation rate by group',"SQL: deduped non-test cancellation and delivery counts by assigned group; two-proportion z-test",f"counts:\n{cancel.to_string(index=False)}\nfree-control rate difference={cd[0]:.6%}, 95% CI [{cd[1]:.6%},{cd[2]:.6%}], z={cd[3]:.6f}, p={cd[4]:.8g}.")
con=duckdb.connect(str(DB),read_only=True)
service=con.execute("""SELECT a.experiment_group,count(*) night_orders,
 sum(CASE WHEN o.delivered_minutes_num<=o.promised_minutes_num THEN 1 ELSE 0 END) on_time_orders,
 avg(o.delivered_minutes_num) avg_delivery_minutes
 FROM orders_clean o JOIN raw_experiment_assignment a USING(customer_id)
 WHERE o.since_launch AND o.is_night GROUP BY 1 ORDER BY 1""").fetchdf();con.close()
service['on_time_pct']=service.on_time_orders/service.night_orders*100
emit('Night on-time and average delivery minutes',"Order-level aggregates on delivered since-launch night orders: avg delivered minutes and on-time share by group",service.to_string(index=False))

# 7. Day halo, zero-filled over every assigned user and each period.
progress('Building zero-filled day-halo panel and bootstrap')
con=duckdb.connect(str(DB),read_only=True)
halo_sql="""WITH periods AS (
 SELECT 'before' period,TIMESTAMP '2026-08-03 00:00:00' start_ts,TIMESTAMP '2026-09-28 00:00:00' end_ts
 UNION ALL SELECT 'after',TIMESTAMP '2026-09-28 00:00:00',TIMESTAMP '2026-11-23 00:00:00'),
 night_user AS (SELECT customer_id,bool_or(is_night) had_night FROM orders_clean WHERE since_launch GROUP BY 1),
 day_counts AS (SELECT customer_id,CASE WHEN created_ist<TIMESTAMP '2026-09-28' THEN 'before' ELSE 'after' END period,
 count(*) day_orders FROM orders_dedup_not_test WHERE status='DELIVERED' AND extract(hour FROM created_ist)>=4
 AND created_ist>=TIMESTAMP '2026-08-03 00:00:00' AND created_ist<TIMESTAMP '2026-11-23 00:00:00' GROUP BY 1,2)
 SELECT a.customer_id,a.experiment_group,coalesce(n.had_night,false) had_night,p.period,
 coalesce(d.day_orders,0)::DOUBLE day_orders
 FROM raw_experiment_assignment a CROSS JOIN periods p
 LEFT JOIN night_user n USING(customer_id) LEFT JOIN day_counts d ON d.customer_id=a.customer_id AND d.period=p.period"""
halo_users=con.execute(halo_sql).fetchdf();con.close()
halo=halo_users.groupby(['experiment_group','had_night','period'],as_index=False).agg(assigned_users=('customer_id','count'),day_orders_per_user=('day_orders','mean'))
halo_overall=halo_users.groupby(['experiment_group','period'],as_index=False).agg(assigned_users=('customer_id','count'),day_orders_per_user=('day_orders','mean'))
changes=halo_overall.pivot(index='experiment_group',columns='period',values='day_orders_per_user');changes['change_after_minus_before']=changes['after']-changes['before']
pair=halo_users.pivot(index=['customer_id','experiment_group'],columns='period',values='day_orders').reset_index();pair['change']=pair['after']-pair['before']
hfree=pair[pair.experiment_group=='free_delivery'].change.to_numpy(float);hctrl=pair[pair.experiment_group=='control'].change.to_numpy(float)
halo_did=hfree.mean()-hctrl.mean();halo_boot=[]
for _ in range(BOOT): halo_boot.append(rng.choice(hfree,len(hfree),True).mean()-rng.choice(hctrl,len(hctrl),True).mean())
halo_ci=np.percentile(halo_boot,[2.5,97.5])
report_halo=halo.to_string(index=False)+'\nGroup overall:\n'+halo_overall.to_string(index=False)+'\nAfter-minus-before by group:\n'+changes.to_string() + f"\nGroup-level DiD (free-control)={halo_did:.8f} day orders/user; customer bootstrap 95% CI [{halo_ci[0]:.8f},{halo_ci[1]:.8f}].\nNight-user status is selected after launch, so subgroup comparisons are correlational; the group-level DiD is the primary halo evidence."
emit('7. Day halo before/after, zero-filled assigned-user panel',halo_sql,report_halo)

report.extend(['','## 8. Plain-English summary'])
report.extend([
 f"1. Night AOV free-control is {obs:.2f}; customer-bootstrap 95% CI [{boot_ci[0]:.2f}, {boot_ci[1]:.2f}].",
 f"2. Balance: city-stratified pre-order share p={cmh_p:.4g}; {cmh_verdict}; this alone does not prove randomisation failed.",
 f"3. Adjusted night-order effect is {b[1]:.5f} per user (95% CI {b[1]-crit*se[1]:.5f} to {b[1]+crit*se[1]:.5f}); raw was 0.09658.",
 f"4. Total delivered orders difference is {diff_total[0]:.5f} per user (95% CI {diff_total[1]:.5f} to {diff_total[2]:.5f}); day {day_diff[0]:+.5f}, night {night_diff[0]:+.5f}.",
 f"5. Novelty: treatment-by-week slope {bw[2]:.6f}; early-to-late change CI [{ci[0]:.5f}, {ci[1]:.5f}].",
 "6. Cancellation and order-level on-time/minutes by group are reported in section 6.",
 f"7. Group-level day-halo DiD is {halo_did:.5f} (95% CI {halo_ci[0]:.5f} to {halo_ci[1]:.5f}); night-user split is correlational.",
 "8. Main caveat: assignment is user-level, while compliance and remaining city/time/demand differences may still affect interpretation.",
])
OUT.write_text('\n'.join(report)+'\n',encoding='utf-8')
print(f'Wrote {OUT}',flush=True)
print(f'Runtime: {perf_counter()-START:.1f}s',flush=True)
print('DONE',flush=True)
