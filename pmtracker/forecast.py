"""Forecast month-end PM completion with logistic regression.

How it works:
1. Go back several days in each past month and list the PMs that were still open that day.
2. Train a model on what happened next: did each open PM get finished by month end?
3. For the current month, add up the chance that each open PM gets finished. PMs already
   done plus that total is the forecast for each cell, and the cells add up to the plant.
"""

from calendar import monthrange

import pandas as pd
from sklearn.compose import make_column_transformer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from pmtracker.report import GOAL, apply_scope, finished_months, round_percent

SNAPSHOT_DAYS = (7, 14, 21, 28) # days of past months the model learns from
MIN_MONTHS = 6 # finished months needed before a forecast is allowed
NUMBERS = ["days_left", "days_open", "plant_pace", "cell_pace"]
CATEGORIES = ["cell", "frequency"]

def load_history(conn, scope=None):
    """Every tracked PM with the day it was planned and the day it was finished."""
    sql = "SELECT cell, frequency, month, planned_start, completed, finished_at FROM work_orders"
    df = apply_scope(pd.read_sql_query(sql, conn), scope).copy()
    df["planned_day"] = pd.to_datetime(df["planned_start"]).dt.day
    finished = pd.to_datetime(df["finished_at"])
    df["finish_day"] = finished.dt.day
    df.loc[finished.dt.strftime("%Y-%m") < df["month"], "finish_day"] = 0 # done before the month began
    return df

def dated_months(history, today):
    """Finished months the model can learn from: their completed PMs have finished dates."""
    dated = history.loc[(history["completed"] == 1) & history["finish_day"].notna(), "month"]
    return finished_months(sorted(dated.unique()), today)

def snapshot(history, month, day):
    """One month as it looked at the end of `day`, using only what was known by then."""
    df = history[history["month"] == month].copy()
    df["done"] = (df["completed"] == 1) & ~(df["finish_day"] > day)
    df["days_left"] = monthrange(int(month[:4]), int(month[5:]))[1] - day
    df["days_open"] = day - df["planned_day"] # negative means it has not been released yet
    # Pace: share of the PMs planned so far that are done. A cell with few PMs leans on the plant.
    released = df[df["planned_day"] <= day]
    plant_pace = released["done"].mean() if len(released) else 0.0
    by_cell = released.groupby("cell")["done"].agg(["sum", "count"])
    cell_pace = (by_cell["sum"] + 5 * plant_pace) / (by_cell["count"] + 5)
    df["plant_pace"] = plant_pace
    df["cell_pace"] = df["cell"].map(cell_pace).fillna(plant_pace)
    return df

def train(history, months):
    """Fit the model on the PMs that were open at each snapshot of the given months."""
    snaps = pd.concat([snapshot(history, m, d) for m in months for d in SNAPSHOT_DAYS])
    still_open = snaps[~snaps["done"]]
    model = make_pipeline(
        make_column_transformer(
            (StandardScaler(), NUMBERS),
            (OneHotEncoder(handle_unknown="ignore"), CATEGORIES),
        ),
        LogisticRegression(max_iter=1000),
    )
    return model.fit(still_open[NUMBERS + CATEGORIES], still_open["completed"])

def predict_cells(model, snap):
    """Scheduled, done and expected month-end completions for each cell."""
    snap = snap.copy()
    snap["expected"] = snap["done"].astype(float)
    still_open = ~snap["done"]
    if still_open.any():
        chance = model.predict_proba(snap.loc[still_open, NUMBERS + CATEGORIES])[:, 1]
        snap.loc[still_open, "expected"] = chance
    out = snap.groupby("cell").agg(
        scheduled=("done", "count"), done=("done", "sum"), expected=("expected", "sum")).reset_index()
    out["percent"] = out["expected"] / out["scheduled"]
    return out

def forecast_month(history, today):
    """Forecast the current month by cell, or None if there is not enough history."""
    month = f"{today.year}-{today.month:02d}"
    months = dated_months(history, today)
    if len(months) < MIN_MONTHS or month not in set(history["month"]):
        return None
    return predict_cells(train(history, months), snapshot(history, month, today.day))

def plant_totals(cells):
    """Add the cells up to the plant number that is measured against the goal."""
    scheduled, done, expected = cells["scheduled"].sum(), cells["done"].sum(), cells["expected"].sum()
    target = next(n for n in range(scheduled + 1) if round_percent(n / scheduled) >= GOAL)
    return{
        "scheduled": int(scheduled),
        "done": int(done),
        "expected": float(expected),
        "percent": float(expected / scheduled),
        "needed": max(int(target - done), 0),  # more completions needed to reach the goal
    }

def project_period(results, months, month, plant):
    """Quarter or year through the current month: finished months plus the forecast."""
    rows = results[results["month"].isin(months) & (results["month"] < month)]
    percents = [*rows["percent"], plant["percent"]]
    return {
        "average": sum(percents) / len(percents),
        "pooled": float((rows["completed"].sum() + plant["expected"]) / (rows["scheduled"].sum() + plant["scheduled"])),
    }
    
def backtest(history, today, test_months=12):
    """Forecast past months using only the months before them, then compare with what happened.
    
    The baseline guesses that a month will end at the average of the months before it.
    """
    months = dated_months(history, today)
    actual = history.groupby("month")["completed"].mean()
    rows = []
    for i in range(max(MIN_MONTHS, len(months) - test_months), len(months)):
        month, earlier = months[i], months[:i]
        model = train(history, earlier)
        for day in SNAPSHOT_DAYS:
            plant = plant_totals(predict_cells(model, snapshot(history, month, day)))
            rows.append({
                "month": month,
                "day": day,
                "actual": actual[month],
                "model": plant["percent"],
                "baseline": actual[earlier].mean(),
            })
    return pd.DataFrame(rows)

def score(tests):
    """Average miss in points, and how often the hit-or-miss call on the goal was right."""
    hit = tests["actual"].map(round_percent) >= GOAL
    rows = []
    for day, group in tests.groupby("day"):
        row = {"day": day}
        for name in ("model", "baseline"):
            row[f"{name}_error"] = (group[name] - group["actual"]).abs().mean() * 100
            row[f"{name}_right"] = ((group[name].map(round_percent) >= GOAL) == hit[group.index]).mean()
        rows.append(row)
    return pd.DataFrame(rows)