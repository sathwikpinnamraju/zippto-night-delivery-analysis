from __future__ import annotations

import re
from typing import Any

import duckdb
import pandas as pd
import streamlit as st


QUESTIONS = {
    "Q1": "How many delivered orders are there after cleaning, all 16 weeks?",
    "Q2": "What is the net GMV by city since launch? Rank the cities.",
    "Q3": "What share of orders since launch are night orders?",
    "Q4": "What is the average order value of night orders and day orders since launch?",
    "Q5": "What is the on-time percentage for night and day orders since launch?",
    "Q6": "What is the contribution margin per order for night and day since launch?",
    "Q7": "Which city has the most negative contribution margin per night order?",
    "Q8": "What is the night repeat rate?",
    "Q9": "What is the refund rate for night and day orders since launch?",
    "Q10": "How many duplicate order rows were removed?",
    "Q11": "How many raw rows have timestamps stamped in UTC?",
    "Q12": "How many night orders per assigned user did free delivery and control place, and what is the lift?",
}

PIPELINE_VALUES = {"Q1": 316981, "Q10": 3702, "Q11": 102224}


def match_question(text: str) -> str | None:
    """Map a natural-language variant of one of the 12 brief questions to its ID."""
    q = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    if not q:
        return None
    rules = [
        ("Q12", ("assigned user", "free delivery", "control", "lift")),
        ("Q11", ("utc", "timestamp", "timestamps", "stamped")),
        ("Q10", ("duplicate", "duplicates", "dedupe")),
        ("Q9", ("refund rate", "refunded gmv", "refunds as percent")),
        ("Q8", ("repeat rate", "repeat customer", "repeat")),
        ("Q7", ("most negative", "which city", "city margin")),
        ("Q6", ("contribution margin", "margin per order", "unit margin")),
        ("Q5", ("on time", "ontime", "promised minutes")),
        ("Q4", ("average order value", "aov", "average gmv")),
        ("Q3", ("share of orders", "night share", "percent night", "percentage night")),
        ("Q2", ("net gmv", "gmv by city")),
        ("Q1", ("delivered orders", "orders after cleaning", "how many orders")),
    ]
    for qid, phrases in rules:
        if any(phrase in q for phrase in phrases):
            return qid
    return None


def verified_answer(qid: str, daily: pd.DataFrame, customers: pd.DataFrame,
                    experiment: pd.DataFrame) -> dict[str, Any]:
    """Compute a verified answer only from dashboard CSV data or stated pipeline constants."""
    d = daily.copy()
    d["is_night"] = d["is_night"].astype(str).str.lower().eq("true")
    if qid in PIPELINE_VALUES:
        value = PIPELINE_VALUES[qid]
        return {
            "answer": f"{value:,} (from the cleaning pipeline)",
            "table": pd.DataFrame([{"value": value, "source": "from the cleaning pipeline"}]),
            "calculation": f"Fixed verified pipeline value: {value}; not derivable from the dashboard CSVs.",
        }
    if qid == "Q2":
        table = d.groupby("city", as_index=False).agg(
            gmv=("gmv", "sum"), refund_gmv=("refund_gmv", "sum"))
        table["net_gmv"] = table.gmv + table.refund_gmv
        table = table[["city", "net_gmv"]].sort_values("net_gmv", ascending=False)
        return {"answer": "Net GMV by city, highest first.", "table": table,
                "calculation": "Per city: sum(gmv + refund_gmv); refund_gmv is already negative."}
    if qid == "Q3":
        n = d.loc[d.is_night, "orders"].sum()
        total = d.orders.sum()
        value = n / total * 100 if total else 0
        return {"answer": f"{value:.2f}%", "table": pd.DataFrame([{"night_orders": n, "orders": total, "night_share_pct": value}]),
                "calculation": "sum(orders where is_night) / sum(orders) * 100"}
    if qid == "Q4":
        table = d.groupby("is_night").apply(
            lambda x: pd.Series({"orders": x.orders.sum(), "gmv": x.gmv.sum(),
                                 "aov": x.gmv.sum() / x.orders.sum() if x.orders.sum() else 0}),
            include_groups=False).reset_index()
        table["period"] = table.is_night.map({True: "night", False: "day"})
        table = table[["period", "orders", "gmv", "aov"]].sort_values("period")
        return {"answer": "; ".join(f"{r.period}: ₹{r.aov:.2f}" for r in table.itertuples()),
                "table": table, "calculation": "AOV = sum(gmv) / sum(orders), grouped by is_night."}
    if qid == "Q5":
        table = d.groupby("is_night", as_index=False).agg(
            orders=("orders", "sum"), ontime_orders=("ontime_orders", "sum"))
        table["on_time_pct"] = table.ontime_orders / table.orders * 100
        table["period"] = table.is_night.map({True: "night", False: "day"})
        table = table[["period", "orders", "ontime_orders", "on_time_pct"]].sort_values("period")
        return {"answer": "; ".join(f"{r.period}: {r.on_time_pct:.2f}%" for r in table.itertuples()),
                "table": table, "calculation": "sum(ontime_orders) / sum(orders) * 100, grouped by is_night."}
    if qid == "Q6":
        table = d.groupby("is_night", as_index=False).agg(
            orders=("orders", "sum"), net_revenue=("net_revenue", "sum"),
            rider_cost=("rider_cost", "sum"), packaging=("packaging", "sum"),
            night_store_cost=("night_store_cost", "sum"))
        table["margin"] = table.net_revenue - table.rider_cost - table.packaging - table.night_store_cost
        table["margin_per_order"] = table.margin / table.orders
        table["period"] = table.is_night.map({True: "night", False: "day"})
        table = table[["period", "orders", "margin", "margin_per_order"]].sort_values("period")
        return {"answer": "; ".join(f"{r.period}: ₹{r.margin_per_order:.2f}/order" for r in table.itertuples()),
                "table": table,
                "calculation": "margin = sum(net_revenue - rider_cost - packaging - night_store_cost); margin/order = margin / sum(orders)."}
    if qid == "Q7":
        n = d[d.is_night].groupby("city", as_index=False).agg(
            orders=("orders", "sum"), net_revenue=("net_revenue", "sum"),
            rider_cost=("rider_cost", "sum"), packaging=("packaging", "sum"),
            night_store_cost=("night_store_cost", "sum"))
        n["margin_per_order"] = (n.net_revenue - n.rider_cost - n.packaging - n.night_store_cost) / n.orders
        n = n.sort_values("margin_per_order")
        return {"answer": f"{n.iloc[0].city}: ₹{n.iloc[0].margin_per_order:.2f} per night order.",
                "table": n[["city", "orders", "margin_per_order"]],
                "calculation": "For night rows, aggregate margin components by city, divide by orders, then sort ascending."}
    if qid == "Q8":
        per_user = customers.groupby("customer_hash", as_index=False).night_orders.sum()
        eligible = per_user[per_user.night_orders > 0]
        repeats = int((eligible.night_orders >= 2).sum())
        pct = repeats / len(eligible) * 100 if len(eligible) else 0
        return {"answer": f"{pct:.2f}% ({repeats:,} of {len(eligible):,} night customers).",
                "table": pd.DataFrame([{"night_customers": len(eligible), "repeat_customers": repeats, "repeat_rate_pct": pct}]),
                "calculation": "Among customers with at least one night order, count customers with 2+ / eligible customers * 100."}
    if qid == "Q9":
        table = d.groupby("is_night", as_index=False).agg(
            gmv=("gmv", "sum"), refund_gmv=("refund_gmv", "sum"))
        table["refund_rate_pct"] = table.refund_gmv.abs() / table.gmv * 100
        table["period"] = table.is_night.map({True: "night", False: "day"})
        table = table[["period", "gmv", "refund_gmv", "refund_rate_pct"]].sort_values("period")
        return {"answer": "; ".join(f"{r.period}: {r.refund_rate_pct:.2f}%" for r in table.itertuples()),
                "table": table, "calculation": "abs(sum(refund_gmv)) / sum(gmv) * 100, attributed by base-order night/day."}
    if qid == "Q12":
        assigned = customers[["customer_hash", "experiment_group"]].drop_duplicates()
        users = assigned.groupby("experiment_group").customer_hash.nunique().rename("assigned_users")
        orders_by_group = d.groupby("experiment_group").orders.sum().rename("night_and_day_orders")
        night_by_group = d[d.is_night].groupby("experiment_group").orders.sum().rename("night_orders")
        table = pd.concat([users, orders_by_group, night_by_group], axis=1).fillna(0).reset_index()
        table["night_orders_per_assigned_user"] = table.night_orders / table.assigned_users
        means = table.set_index("experiment_group").night_orders_per_assigned_user
        free, control = float(means["free_delivery"]), float(means["control"])
        lift = (free / control - 1) * 100 if control else 0
        return {"answer": f"free_delivery={free:.4f}; control={control:.4f}; lift={lift:.2f}%.",
                "table": table[["experiment_group", "assigned_users", "night_orders", "night_orders_per_assigned_user"]],
                "calculation": "For each assigned group: sum(since-launch night orders) / distinct assigned users; lift=(free/control-1)*100."}
    if qid == "Q1":
        return verified_answer("Q1", daily, customers, experiment)
    if qid == "Q10":
        return verified_answer("Q10", daily, customers, experiment)
    if qid == "Q11":
        return verified_answer("Q11", daily, customers, experiment)
    raise ValueError("Unknown verified question.")


def _build_memory_db(daily: pd.DataFrame, customers: pd.DataFrame,
                     experiment: pd.DataFrame) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute("SET enable_external_access=false")
    for name, frame in (("fact_daily", daily), ("fact_customer_week", customers),
                        ("experiment_weekly", experiment)):
        con.register(f"_{name}_data", frame)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM _{name}_data")
        con.unregister(f"_{name}_data")
    return con


def execute_safe_select(sql: str, daily: pd.DataFrame, customers: pd.DataFrame,
                        experiment: pd.DataFrame, max_rows: int = 200) -> tuple[pd.DataFrame, bool]:
    """Execute one SELECT/WITH against only in-memory dashboard CSV tables."""
    statements = duckdb.extract_statements(sql)
    if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
        raise ValueError("Only one SELECT query is allowed.")
    blocked = re.compile(
        r"\b(read_csv|read_parquet|read_json|read_blob|glob|query_table|duckdb_[a-z0-9_]*|"
        r"information_schema|pg_catalog|sqlite_[a-z0-9_]*)\b", re.IGNORECASE)
    if blocked.search(sql):
        raise ValueError("That query uses a function or catalog outside the dashboard tables.")
    con = _build_memory_db(daily, customers, experiment)
    try:
        cursor = con.execute(sql)
        rows = cursor.fetchmany(max_rows + 1)
        truncated = len(rows) > max_rows
        rows = rows[:max_rows]
        result = pd.DataFrame(rows, columns=[d[0] for d in cursor.description])
        return result, truncated
    finally:
        con.close()


def _secret(name: str) -> str | None:
    try:
        value = st.secrets[name]
    except Exception:
        return None
    return str(value) if value else None


def _generate_sql(question: str, daily: pd.DataFrame, customers: pd.DataFrame,
                  experiment: pd.DataFrame) -> str:
    api_key = _secret("OPENAI_API_KEY")
    model = _secret("OPENAI_MODEL")
    if not api_key:
        raise RuntimeError("Free-form questions need OPENAI_API_KEY in Streamlit secrets. The 12 verified questions work without a key.")
    if not model:
        raise RuntimeError("Free-form questions need OPENAI_MODEL in Streamlit secrets.")
    from openai import OpenAI

    schema = "\n".join([
        f"fact_daily({', '.join(daily.columns)})",
        f"fact_customer_week({', '.join(customers.columns)})",
        f"experiment_weekly({', '.join(experiment.columns)})",
    ])
    prompt = f"""Write exactly one DuckDB SELECT query, or the word UNANSWERABLE.
Use only these tables and columns:
{schema}
Definitions:
night = is_night; AOV = sum(gmv)/sum(orders);
margin = sum(net_revenue - rider_cost - packaging - night_store_cost);
margin per order = margin/sum(orders);
net GMV = sum(gmv + refund_gmv) (refunds are already negative);
on-time % = sum(ontime_orders)/sum(orders)*100;
data covers only the 8 weeks since launch.
Do not invent values. The query must produce the evidence for the user's question.
Return only SQL (or UNANSWERABLE), no markdown."""
    response = OpenAI(api_key=api_key).chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": prompt},
                  {"role": "user", "content": question}],
        temperature=0,
    )
    return (response.choices[0].message.content or "").strip()


def render_ask_data(daily: pd.DataFrame, customers: pd.DataFrame,
                    experiment: pd.DataFrame) -> None:
    st.subheader("Ask the data")
    st.caption("Choose a verified business question or ask a free-form question.")
    ids = list(QUESTIONS)
    for start in range(0, len(ids), 4):
        columns = st.columns(4)
        for col, qid in zip(columns, ids[start:start + 4]):
            if col.button(qid, key=f"ask_button_{qid}", help=QUESTIONS[qid], use_container_width=True):
                st.session_state["ask_verified_qid"] = qid
    with st.form("ask_data_form", clear_on_submit=False):
        question = st.text_input("Question", placeholder="For example: What is the night repeat rate?")
        submitted = st.form_submit_button("Ask")
    if submitted and question.strip():
        qid = match_question(question)
        st.session_state.pop("ask_verified_qid", None)
        if qid:
            st.session_state["ask_verified_qid"] = qid
            st.session_state.pop("ask_freeform_question", None)
        else:
            st.session_state["ask_freeform_question"] = question.strip()
            st.session_state.pop("ask_verified_qid", None)

    qid = st.session_state.get("ask_verified_qid")
    if qid:
        result = verified_answer(qid, daily, customers, experiment)
        st.markdown(f"**{qid}: {QUESTIONS[qid]}**")
        st.success(result["answer"])
        st.dataframe(result["table"], hide_index=True, use_container_width=True)
        st.caption("Calculation used")
        st.code(result["calculation"], language="text")

    freeform = st.session_state.get("ask_freeform_question")
    if freeform:
        st.markdown(f"**Question:** {freeform}")
        try:
            sql = _generate_sql(freeform, daily, customers, experiment)
            if sql.strip().upper() == "UNANSWERABLE":
                st.info("The available dashboard data cannot answer that question.")
            else:
                st.caption("SQL generated for this question")
                st.code(sql, language="sql")
                result, truncated = execute_safe_select(sql, daily, customers, experiment, max_rows=200)
                if result.empty:
                    st.info("The query returned no rows, so the available data has no result for that question.")
                else:
                    st.success(f"The query returned {len(result)} result row(s).")
                    st.dataframe(result, hide_index=True, use_container_width=True)
                    if truncated:
                        st.caption("Showing the first 200 rows.")
        except ValueError as exc:
            st.warning(str(exc))
        except RuntimeError as exc:
            st.info(str(exc))
        except Exception:
            st.error("I couldn't complete that query. Please rephrase the question or try again.")
