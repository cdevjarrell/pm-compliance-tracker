from datetime import date

import pandas as pd
import pytest

from pmtracker.forecast import backtest, forecast_month, plant_totals, project_period, snapshot

JUL_15 = date(2026, 7, 15)

def make_history(months, per_month=20, finished_by_15=10, missed=2):
    """PMs planned on day 1. Some finish on day 5, some are missed, the rest on day 25."""
    rows = []
    for month in months:
        for i in range(per_month):
            is_miss = i >= per_month - missed
            rows.append({
                "cell": "4400.4" if i % 2 else "SBC",
                "frequency": "Monthly",
                "month": month,
                "planned_day": 1,
                "completed": 0 if is_miss else 1,
                "finish_day": None if is_miss else (5 if i < finished_by_15 else 25),
            })
    df = pd.DataFrame(rows)
    df["finish_day"] = df["finish_day"].astype(float)
    return df

SIX_MONTHS = [f"2026-{m:02d}" for m in range(1, 7)]

def current_month():
    """July on the 15th: 10 of 20 done, the other 10 still open."""
    return make_history(["2026-07"], missed=10)

def test_snapshot_hides_what_was_not_known_yet():
    history = make_history(["2026-06"])
    assert snapshot(history, "2026-06", 14)["done"].sum() == 10  # day 25 finishes are still open
    assert snapshot(history, "2026-06", 25)["done"].sum() == 18

def test_no_forecast_without_enough_history():
    history = pd.concat([make_history(SIX_MONTHS[:3]), current_month()], ignore_index=True)
    assert forecast_month(history, JUL_15) is None

def test_forecast_adds_expected_finishes_to_done():
    history = pd.concat([make_history(SIX_MONTHS), current_month()], ignore_index=True)
    plant = plant_totals(forecast_month(history, JUL_15))
    assert (plant["scheduled"], plant["done"]) == (20, 10)
    # In past months 8 of the 10 PMs open at this point were finished, so expect about 18
    assert plant["expected"] == pytest.approx(18, abs=0.5)
    assert plant["needed"] == 9  # 19 of 20 is 95%

def test_project_period_averages_months_with_the_forecast():
    results = pd.DataFrame({
        "month": ["2026-10", "2026-11", "2026-12"],
        "scheduled": [100, 100, 200],
        "completed": [100, 90, 50],  # December is in progress, so its 50 is replaced by the forecast
        "percent": [1.0, 0.9, 0.25],
    })
    plant = {"scheduled": 200, "expected": 160.0, "percent": 0.8}
    result = project_period(results, ["2026-10", "2026-11", "2026-12"], "2026-12", plant)
    assert result["average"] == pytest.approx(0.9)
    assert result["pooled"] == pytest.approx(350 / 400)

def test_backtest_only_scores_months_with_enough_history_before_them():
    months = SIX_MONTHS + ["2026-07", "2026-08"]
    tests = backtest(make_history(months), date(2026, 9, 10))
    assert sorted(tests["month"].unique()) == ["2026-07", "2026-08"]
    assert tests["baseline"].tolist() == pytest.approx([0.9] * 8)  # 2 months x 4 snapshot days