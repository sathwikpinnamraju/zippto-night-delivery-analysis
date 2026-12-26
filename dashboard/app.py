from pathlib import Path
import sys
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
sys.path.insert(0,str(Path(__file__).parent))
from ask_data import render_ask_data

DATA = Path(__file__).parent / "data"
FILES = {"fact_daily": DATA / "fact_daily.csv", "fact_customer_week": DATA / "fact_customer_week.csv", "experiment_weekly": DATA / "experiment_weekly.csv"}

st.set_page_config(page_title="Zippto Night Owl", page_icon="🌙", layout="wide")

@st.cache_data(show_spinner="Loading dashboard CSVs...")
def load_data():
    daily = pd.read_csv(FILES["fact_daily"], parse_dates=["date"])
    customers = pd.read_csv(FILES["fact_customer_week"], dtype={"customer_hash": "string"})
    experiment = pd.read_csv(FILES["experiment_weekly"])
    daily["is_night"] = daily["is_night"].astype(str).str.lower().eq("true")
    return daily, customers, experiment

daily, customers, experiment = load_data()


# Shared contribution margin calculation: sum components, then divide by total orders.
def margin_per_order(frame, orders_col="orders", revenue_col="net_revenue",
                     rider_col="rider_cost", packaging_col="packaging", store_col="night_store_cost"):
    # DataFrame inputs need column sums; apply(axis=1) passes a row Series of scalars.
    if isinstance(frame, pd.Series):
        order_count = frame[orders_col]
        total_margin = (frame[revenue_col] - frame[rider_col]
                        - frame[packaging_col] - frame[store_col])
    else:
        order_count = frame[orders_col].sum()
        total_margin = (frame[revenue_col].sum() - frame[rider_col].sum()
                        - frame[packaging_col].sum() - frame[store_col].sum())
    return total_margin / order_count if order_count else 0.0

def aggregate_margin(frame):
    return (frame["net_revenue"].sum() - frame["rider_cost"].sum()
            - frame["packaging"].sum() - frame["night_store_cost"].sum())

def baseline_metrics(frame):
    night_frame = frame[frame.is_night]
    day_frame = frame[~frame.is_night]
    n_orders = int(frame.orders.sum())
    night_orders = int(night_frame.orders.sum())
    total_margin = aggregate_margin(frame)
    night_margin = aggregate_margin(night_frame)
    day_margin = aggregate_margin(day_frame)
    repeat_user = customers.groupby("customer_hash",as_index=False).night_orders.sum()
    repeat_rate = (repeat_user.loc[repeat_user.night_orders>0,"night_orders"].ge(2).mean()*100)
    ontime_n = night_frame.ontime_orders.sum()/night_orders*100
    day_orders = int(day_frame.orders.sum())
    ontime_d = day_frame.ontime_orders.sum()/day_orders*100
    city_parts=night_frame.groupby("city",as_index=False).agg(
        orders=("orders","sum"),net_revenue=("net_revenue","sum"),rider_cost=("rider_cost","sum"),
        packaging=("packaging","sum"),night_store_cost=("night_store_cost","sum"))
    city_parts["margin_per_order"]=city_parts.apply(margin_per_order,axis=1)
    city_night=dict(zip(city_parts.city,city_parts.margin_per_order))
    return n_orders,night_orders,total_margin/n_orders,night_margin/night_orders,day_margin/day_orders,repeat_rate,ontime_n,ontime_d,city_night

(base_orders,base_night,base_overall_mpo,base_night_mpo,base_day_mpo,
 base_repeat,base_night_ontime,base_day_ontime,base_city_night)=baseline_metrics(daily)
checks = {
    "orders": (base_orders,173726,0.01),
    "night orders": (base_night,29343,0.01),
    "overall margin/order": (base_overall_mpo,77.13,0.02),
    "night margin/order": (base_night_mpo,-21.52,0.02),
    "day margin/order": (base_day_mpo,97.17,0.02),
    "night repeat rate (%)": (base_repeat,85.72,0.02),
    "night on-time (%)": (base_night_ontime,80.31,0.02),
    "day on-time (%)": (base_day_ontime,66.58,0.02),
    "Hyderabad night margin/order": (base_city_night.get("Hyderabad",float("nan")),-52.14,0.02),
    "Gurugram night margin/order": (base_city_night.get("Gurugram",float("nan")),-50.65,0.02),
    "Mumbai night margin/order": (base_city_night.get("Mumbai",float("nan")),-9.41,0.02),
    "Bengaluru night margin/order": (base_city_night.get("Bengaluru",float("nan")),-1.77,0.02),
}
failed=[label for label,(actual,expected,tolerance) in checks.items()
        if abs(float(actual)-expected)>tolerance]
if failed:
    st.warning("Baseline checks failed: " + ", ".join(failed))
sizes = {name: path.stat().st_size for name,path in FILES.items()}
total_mb = sum(sizes.values()) / (1024*1024)

st.title("Zippto Night Owl")
st.caption("Night delivery performance, unit economics, and experiment readout")

with st.sidebar:
    st.header("Filters")
    city_opts=sorted(daily.city.dropna().unique().tolist())
    cities=st.multiselect("City",city_opts,default=city_opts)
    band_opts=[x for x in ["00-04","04-06","06-10","10-16","16-22","22-24"] if x in set(daily.hour_band)]
    bands=st.multiselect("Hour band",band_opts,default=band_opts)
    wmin,wmax=int(daily.week_no.min()),int(daily.week_no.max())
    week_range=st.slider("Week",min_value=wmin,max_value=wmax,value=(wmin,wmax))
    groups=["control","free_delivery"]
    group_choice=st.selectbox("Experiment group",["all"]+groups)
    tod=st.radio("Night / Day",["Both","Night","Day"],horizontal=False)

filtered=daily[daily.city.isin(cities)&daily.hour_band.isin(bands)&daily.week_no.between(*week_range)].copy()
if group_choice!="all": filtered=filtered[filtered.experiment_group==group_choice]
if tod=="Night": filtered=filtered[filtered.is_night]
elif tod=="Day": filtered=filtered[~filtered.is_night]

# Apply the same city/week/group and time selection to customer-week data where fields exist.
cf=customers[customers.city.isin(cities)&customers.week_no.between(*week_range)].copy()
if group_choice!="all": cf=cf[cf.experiment_group==group_choice]
orders=int(filtered.orders.sum())
gmv=filtered.gmv.sum(); netrev=filtered.net_revenue.sum()
margin=(filtered.net_revenue-filtered.rider_cost-filtered.packaging-filtered.night_store_cost).sum()
mpo=margin_per_order(filtered)
aov=gmv/orders if orders else 0
on_time=filtered.ontime_orders.sum()/orders*100 if orders else 0
if tod=="Day" or "00-04" not in bands:
    repeat_label="n/a"
else:
    # Sum each customer's night orders across selected weeks before defining the cohort.
    selected_users=(cf.groupby("customer_hash",as_index=False).night_orders.sum())
    eligible=selected_users[selected_users.night_orders>=1]
    repeaters=int((eligible.night_orders>=2).sum())
    repeat_label=f"{(repeaters/len(eligible)*100 if len(eligible) else 0):.2f}%"

k=st.columns(7)
k[0].metric("Orders",f"{orders:,}")
k[1].metric("GMV",f"₹{gmv/1e7:,.2f} Cr")
k[2].metric("AOV",f"₹{aov:,.2f}")
k[3].metric("Net revenue",f"₹{netrev/1e7:,.2f} Cr")
k[4].metric("Margin / order",f"₹{mpo:,.2f}")
k[5].metric("Night repeat %",repeat_label)
k[6].metric("On-time",f"{on_time:.2f}%")

# Overview
one,two,three,four,five,six,seven=st.tabs(["Overview","Unit economics","Drill-down","Experiment","Data notes","Data checks","Ask the data"])
with one:
    st.info("**Full-period findings (not filtered)** — Night orders lose about ₹21.52 each (day earns ₹97.17). Free delivery lifts night orders about 15%, but the lift fades to about 0% by week 8 and costs ₹12.48 per assigned user.")
    st.subheader("Weekly orders and margin per order")
    weekly=filtered.groupby(["week_no","is_night"],as_index=False).agg(orders=("orders","sum"),net_revenue=("net_revenue","sum"),rider=("rider_cost","sum"),packaging=("packaging","sum"),store=("night_store_cost","sum"))
    weekly["margin_per_order"]=weekly.apply(lambda r: margin_per_order(r,revenue_col="net_revenue",rider_col="rider",packaging_col="packaging",store_col="store"),axis=1)
    weekly["period"]=weekly.is_night.map({True:"Night",False:"Day"})
    time_colors={"Day":"#2F80ED","Night":"#F2994A"}
    orders_fig=px.line(weekly,x="week_no",y="orders",color="period",color_discrete_map=time_colors,markers=True,title="Orders per week")
    orders_fig.update_layout(xaxis_title="Week since launch",yaxis_title="Orders")
    orders_fig.update_yaxes(tickformat=",d")
    st.plotly_chart(orders_fig,use_container_width=True)
    margin_fig=px.line(weekly,x="week_no",y="margin_per_order",color="period",color_discrete_map=time_colors,markers=True,title="Contribution margin per order")
    margin_fig.update_layout(xaxis_title="Week since launch",yaxis_title="Margin per order (₹)")
    margin_fig.update_yaxes(tickprefix="₹",tickformat=",.2f")
    st.plotly_chart(margin_fig,use_container_width=True)
    city=filtered.groupby("city",as_index=False).agg(orders=("orders","sum"),gmv=("gmv","sum"),net_revenue=("net_revenue","sum"),rider=("rider_cost","sum"),packaging=("packaging","sum"),store=("night_store_cost","sum"),ontime=("ontime_orders","sum"))
    city["aov"]=city.gmv/city.orders
    city["margin_per_order"]=city.apply(lambda r: margin_per_order(r,revenue_col="net_revenue",rider_col="rider",packaging_col="packaging",store_col="store"),axis=1)
    city["on_time_pct"]=city.ontime/city.orders*100
    st.subheader("City summary")
    st.dataframe(city[["city","orders","gmv","aov","margin_per_order","on_time_pct"]].sort_values("orders",ascending=False),hide_index=True,use_container_width=True)

with two:
    st.subheader("Margin build-up")
    econ=filtered.groupby("is_night",as_index=False).agg(gmv=("gmv","sum"),discount=("discount","sum"),delivery_fee=("delivery_fee","sum"),net_revenue=("net_revenue","sum"),rider=("rider_cost","sum"),packaging=("packaging","sum"),store=("night_store_cost","sum"),orders=("orders","sum"))
    econ["margin"]=econ.net_revenue-econ.rider-econ.packaging-econ.store
    econ["margin_per_order"]=econ.apply(lambda r: margin_per_order(r,revenue_col="net_revenue",rider_col="rider",packaging_col="packaging",store_col="store"),axis=1)
    for _,check_row in econ.iterrows():
        assert abs(float(check_row.margin)-float(check_row.margin_per_order*check_row.orders))<1e-7, f"{('Night' if check_row.is_night else 'Day')} waterfall margin does not equal margin/order times orders"
    assert abs(float(econ.margin.sum())-float(mpo*orders))<1e-7, "Combined waterfall margin does not equal the KPI margin/order times orders"
    no_filters=(len(cities)==len(city_opts) and len(bands)==len(band_opts) and week_range==(wmin,wmax) and group_choice=="all" and tod=="Both")
    if no_filters:
        unfiltered=econ.set_index("is_night")
        assert abs(float(unfiltered.loc[False,"net_revenue"])-20067264.76)<0.02, "Unfiltered day net revenue check failed"
        assert abs(float(unfiltered.loc[False,"margin"])-14030313.76)<0.02, "Unfiltered day margin check failed"
        assert abs(float(unfiltered.loc[True,"net_revenue"])-3336581.57)<0.02, "Unfiltered night net revenue check failed"
        assert abs(float(unfiltered.loc[True,"margin"])-(-631513.43))<0.02, "Unfiltered night margin check failed"
    for _,r in econ.iterrows():
        period="Night" if r.is_night else "Day"
        cost_of_goods=0.78*(r.gmv-r.discount)
        vals=[r.gmv,-r.discount,-cost_of_goods,r.delivery_fee,r.net_revenue,-r.rider,-r.packaging,-r.store,0]
        fig=go.Figure(go.Waterfall(x=["GMV","Discount","Cost of goods","Delivery fees","Net revenue","Rider","Packaging","Store cost","Margin"],measure=["relative","relative","relative","relative","total","relative","relative","relative","relative"],y=vals,
            increasing={"marker":{"color":"#2F80ED"}},decreasing={"marker":{"color":"#F2994A"}},totals={"marker":{"color":"#27AE60"}}))
        fig.add_trace(go.Bar(x=["Margin"],y=[r.margin],base=0,width=0.65,
            marker_color="#27AE60" if r.margin>=0 else "#D62728",showlegend=False,
            hovertemplate="Margin: ₹%{y:,.2f}<extra></extra>"))
        fig.update_layout(title=f"{period} margin build-up",showlegend=False,barmode="overlay",xaxis_title="Margin component",yaxis_title="₹")
        fig.update_yaxes(tickprefix="₹",tickformat=",.0f")
        st.plotly_chart(fig,use_container_width=True)
    hour_bands=["00-04","04-06","06-10","10-16","16-22","22-24"]
    selected_band_order=[label for label in hour_bands if label in bands]
    band=(filtered.groupby("hour_band",as_index=False).agg(orders=("orders","sum"),rev=("net_revenue","sum"),rider=("rider_cost","sum"),pack=("packaging","sum"),store=("night_store_cost","sum"))
          .set_index("hour_band").reindex(selected_band_order,fill_value=0).rename_axis("hour_band").reset_index())
    band["hour_band"]=band["hour_band"].astype(str)
    band["margin_per_order"]=band.apply(lambda r: margin_per_order(r,revenue_col="rev",rider_col="rider",packaging_col="pack",store_col="store"),axis=1)
    band_fig=px.bar(band,x="hour_band",y="margin_per_order",hover_data={"orders":True},title="Margin per order by hour band")
    band_fig.update_layout(xaxis_title="Hour band (IST)",yaxis_title="Margin per order (₹)")
    band_fig.update_xaxes(type="category",categoryorder="array",categoryarray=selected_band_order)
    band_fig.update_yaxes(tickprefix="₹",tickformat=",.2f")
    st.plotly_chart(band_fig,use_container_width=True)
    st.caption("No delivered orders between 04:00 and 06:00 since launch.")
    st.subheader("Break-even")
    st.caption("Full-period result; not affected by dashboard filters. Orders per store-night versus break-even.")
    breakeven=pd.DataFrame([
        {"City":"Bengaluru","Actual orders / store-night":45.0,"Break-even orders / store-night":46.6},
        {"City":"Mumbai","Actual orders / store-night":40.1,"Break-even orders / store-night":47.9},
        {"City":"Gurugram","Actual orders / store-night":23.4,"Break-even orders / store-night":48.2},
        {"City":"Hyderabad","Actual orders / store-night":22.6,"Break-even orders / store-night":46.3},
        {"City":"Overall","Actual orders / store-night":32.7,"Break-even orders / store-night":47.2},
    ])
    st.dataframe(breakeven,hide_index=True,use_container_width=True)

with three:
    st.subheader("Store and hour detail")
    city_pick=st.selectbox("Drill-down city",sorted(filtered.city.unique())) if not filtered.empty else None
    if city_pick:
        d=filtered[filtered.city==city_pick]
        stores=d.groupby(["store_id","is_night"],as_index=False).agg(orders=("orders","sum"),rev=("net_revenue","sum"),rider=("rider_cost","sum"),pack=("packaging","sum"),store=("night_store_cost","sum"))
        stores["margin_per_order"]=stores.apply(lambda r: margin_per_order(r,revenue_col="rev",rider_col="rider",packaging_col="pack",store_col="store"),axis=1)
        st.dataframe(stores,hide_index=True,use_container_width=True)
        hours=d.groupby(["hour","is_night"],as_index=False).agg(orders=("orders","sum"),rev=("net_revenue","sum"),rider=("rider_cost","sum"),pack=("packaging","sum"),store=("night_store_cost","sum"))
        hours["margin_per_order"]=hours.apply(lambda r: margin_per_order(r,revenue_col="rev",rider_col="rider",packaging_col="pack",store_col="store"),axis=1)
        st.dataframe(hours.sort_values("hour"),hide_index=True,use_container_width=True)

with four:
    st.subheader("Experiment weekly readout")
    st.caption("This tab ignores the city, hour band, week range, experiment group, and Night/Day filters. It shows the full assigned-user experiment.")
    experiment_fig=px.line(experiment,x="week_no",y=["free_orders_per_user","control_orders_per_user"],markers=True,title="Weekly night orders per assigned user")
    experiment_fig.update_layout(xaxis_title="Week since launch",yaxis_title="Night orders per assigned user")
    experiment_fig.update_yaxes(tickformat=",.3f")
    st.plotly_chart(experiment_fig,use_container_width=True)
    experiment["lift_ci_plus"]=experiment.lift_ci_high-experiment.lift_pct
    experiment["lift_ci_minus"]=experiment.lift_pct-experiment.lift_ci_low
    lift_fig=px.bar(experiment,x="week_no",y="lift_pct",error_y="lift_ci_plus",error_y_minus="lift_ci_minus",title="Free-delivery lift by week")
    lift_fig.update_layout(xaxis_title="Week since launch",yaxis_title="Lift (%)")
    lift_fig.update_yaxes(ticksuffix="%",tickformat=",.1f")
    st.plotly_chart(lift_fig,use_container_width=True)
    st.dataframe(experiment[["week_no","lift_pct","lift_ci_low","lift_ci_high","margin_difference_per_user"]],hide_index=True)
    st.info("Observed lift fades from about +37% in week 1 to about 0% in week 8.")

with five:
    st.subheader("Data notes")
    st.markdown("""
- **3,702** duplicate extra rows removed (17 test groups, 123 refund groups; 1,547 cross-source and 2,155 same-source groups); app copy retained for cross-source duplicates.
- **102,359** non-canonical city spellings mapped; **0** unmapped.
- **900** test rows removed (`is_test` or `C_TEST_QA`).
- **102,224** UTC-stamped rows converted from UTC to IST; no-offset app timestamps treated as IST.
- **10,005** refunds kept separately and attributed to the base order's date, hour, city and store.
- **8,661** cancelled orders counted and excluded from delivered-order output.
- **316,981** final delivered orders.
- Aggregated CSV input; raw customer IDs are not included. Customer-week IDs are MD5 hashes.

**Checked and clean**
- GMV outliers; invalid delivered/promised minutes; discount anomalies: 0 rows.
- Store/rider/customer city mismatches; orders before signup; promo/discount attribution mismatches: 0 rows.
- Order ID format anomalies; refund amounts above base GMV; unexpected statuses; out-of-range timestamps: 0 rows.
- Fees follow the expected policy: day ₹15, control night ₹25, free-delivery night ₹0.
""")

st.markdown("---")
st.caption("Definitions: night = 00:00–04:00 IST; since launch = on/after 28 Sep 2026 IST; delivered orders only.")

with six:
    st.subheader("Data checks")
    for label,(actual,expected,tolerance) in checks.items():
        st.write(f"{'PASS' if abs(float(actual)-expected)<=tolerance else 'FAIL'} — {label}: {actual:.2f} (expected {expected:.2f})")
    st.write("CSV sizes: " + " · ".join(f"{k} {v/1024/1024:.2f} MB" for k,v in sizes.items()) + f" · total {total_mb:.2f} MB")

with seven:
    render_ask_data(daily,customers,experiment)
