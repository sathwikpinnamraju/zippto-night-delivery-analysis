from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from dashboard import ask_data


DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture(scope="module")
def frames():
    daily = pd.read_csv(DATA / "fact_daily.csv", parse_dates=["date"])
    customers = pd.read_csv(DATA / "fact_customer_week.csv", dtype={"customer_hash": "string"})
    experiment = pd.read_csv(DATA / "experiment_weekly.csv")
    return daily, customers, experiment


def test_verified_question_values(frames):
    daily, customers, experiment = frames
    assert round(float(ask_data.verified_answer("Q3", daily, customers, experiment)["table"].night_share_pct.iloc[0]), 2) == 16.89
    q4 = ask_data.verified_answer("Q4", daily, customers, experiment)["table"].set_index("period")
    assert round(float(q4.loc["night", "aov"]), 2) == 475.08
    assert round(float(q4.loc["day", "aov"]), 2) == 575.30
    q5 = ask_data.verified_answer("Q5", daily, customers, experiment)["table"].set_index("period")
    assert round(float(q5.loc["night", "on_time_pct"]), 2) == 80.31
    assert round(float(q5.loc["day", "on_time_pct"]), 2) == 66.58
    q6 = ask_data.verified_answer("Q6", daily, customers, experiment)["table"].set_index("period")
    assert round(float(q6.loc["night", "margin_per_order"]), 2) == -21.52
    assert round(float(q6.loc["day", "margin_per_order"]), 2) == 97.17
    assert round(float(ask_data.verified_answer("Q8", daily, customers, experiment)["table"].repeat_rate_pct.iloc[0]), 2) == 85.72
    q9 = ask_data.verified_answer("Q9", daily, customers, experiment)["table"].set_index("period")
    assert round(float(q9.loc["night", "refund_rate_pct"]), 2) == 2.72
    assert round(float(q9.loc["day", "refund_rate_pct"]), 2) == 1.81
    q12 = ask_data.verified_answer("Q12", daily, customers, experiment)["table"].set_index("experiment_group")
    assert round(float(q12.loc["free_delivery", "night_orders_per_assigned_user"]), 4) == 0.7467
    assert round(float(q12.loc["control", "night_orders_per_assigned_user"]), 4) == 0.6501
    lift = (q12.loc["free_delivery", "night_orders_per_assigned_user"] /
            q12.loc["control", "night_orders_per_assigned_user"] - 1) * 100
    assert round(float(lift), 2) == 14.85


def test_pipeline_values_labeled(frames):
    daily, customers, experiment = frames
    for qid, expected in (("Q1", 316981), ("Q10", 3702), ("Q11", 102224)):
        result = ask_data.verified_answer(qid, daily, customers, experiment)
        assert f"{expected:,}" in result["answer"]
        assert "from the cleaning pipeline" in result["answer"]


def test_unrelated_text_does_not_match():
    assert ask_data.match_question("What is the weather tomorrow?") is None


def test_free_form_needs_key(monkeypatch, frames):
    monkeypatch.setattr(ask_data, "_secret", lambda name: None)
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        ask_data._generate_sql("What happened?", *frames)


def test_safe_select_and_reject_drop(frames):
    result, truncated = ask_data.execute_safe_select("SELECT count(*) AS n FROM fact_daily", *frames)
    assert result.loc[0, "n"] == len(frames[0])
    assert not truncated
    with pytest.raises(ValueError, match="Only one SELECT"):
        ask_data.execute_safe_select("DROP TABLE fact_daily", *frames)
    with pytest.raises(ValueError, match="Only one SELECT"):
        ask_data.execute_safe_select("WITH x AS (SELECT 1) DELETE FROM x", *frames)


def test_streamlit_app_ask_tab_without_api_key():
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()
    assert len(app.exception) == 0
    app.button(key="ask_button_Q3").click().run()
    assert len(app.exception) == 0
    assert any("16.89%" in getattr(node, "value", "") for node in app.success)
