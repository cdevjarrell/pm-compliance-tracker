"""Forecast page: will the plant finish this month, quarter, and year at the goal?"""

from datetime import date
from pathlib import Path

import streamlit as st

from pmtracker.database import connect
from pmtracker.forecast import(
    MIN_MONTHS, backtest, forecast_month, load_history, plant_totals, project_period, score,
)
from pmtracker.report import GOAL, format_percent, month_results, quarter_of, round_percent
from pmtracker.settings import load_scope

DB_PATH = Path("pm_tracker.db")

st.set_page_config(page_title="Forecast", layout="wide")
st.title("Forecast")

if not DB_PATH.exists():
    st.info("No data yet. Import exports with the command line first, then refresh this page.")
    st.stop()

today = date.today()
conn = connect(DB_PATH)
scope = load_scope()
history = load_history(conn, scope)
results = month_results(conn, today.year, scope)
samples = conn.execute("SELECT COUNT(*) FROM imports WHERE filename LIKE '%sample%'").fetchone()[0]
conn.close()

if samples:
    st.warning("This database holds synthetic sample data. The forecast and its accuracy say nothing about the real plant.")

@st.cache_data(show_spinner="Training the forecast model...")
def run_model(history, today):
    cells, tests = forecast_month(history, today), backtest(history, today)
    if cells is None or tests.empty:
        return None, None
    return cells, score(tests)

cells, accuracy = run_model(history, today)
if cells is None:
    st.info(f"The forecast needs PMs planned this month and more than {MIN_MONTHS} finished months with finish dates.")
    st.stop()

plant = plant_totals(cells)
nearest = accuracy.loc[(accuracy["day"] - today.day).abs().idxmin()]
usual_miss = nearest["model_error"] 

def vs_goal(value):
    return f"{format_percent(round_percent(value) - GOAL, signed=True)} vs goal"

# ---------- This Month ----------
st.subheader(f"{today:%B %Y} month-end forecast")
a, b, c = st.columns(3)
a.metric("Forecast", format_percent(plant["percent"]), vs_goal(plant["percent"]))
b.metric("Done so far", f"{plant['done']} of {plant['scheduled']}")
c.metric(f"More needed for {GOAL:.0%}", plant["needed"])

gap = (plant["percent"] - GOAL) * 100
if abs(gap) <= usual_miss:
    st.info("Too close to call. The forecast is within its usual miss of the goal.")
elif gap > 0:
    st.success("Likely to reach the goal.")
else:
    st.error("Likely to miss the goal.")
st.caption(f"Test forecasts from around this point in the month missed by {usual_miss:.1f} points on average.")

# ---------- Quarter and Year ----------
st.subheader("Quarter and year through this month")
month = f"{today.year}-{today.month:02d}"
quarter = quarter_of(today.month)
year_months = [f"{today.year}-{m:02d}" for m in range(1, 13)]
quarter_months = year_months[(quarter - 1) * 3 : quarter * 3]
left, right = st.columns(2)
for column, label, months in ((left, f"Q{quarter}", quarter_months), (right, str(today.year), year_months)):
    period = project_period(results, months, month, plant)
    column.metric(f"{label} (average of months)", format_percent(period["average"]), vs_goal(period["average"]))
    column.caption(f"Pooled: {format_percent(period['pooled'])}")
    
# ---------- By Cell ----------
st.subheader("By Cell")
shown = cells.assign(
    expected=cells["expected"].round(1),
    percent=cells["percent"].map(format_percent),
)
st.dataframe(shown, hide_index=True, width="stretch", column_config={
    "cell": "Cell", "scheduled": "Scheduled", "done": "Done so far",
    "expected": "Expected by month end", "percent": "Forecast",
})
st.caption(f"Only the plant total is measured against the {GOAL:.0%} goal.")

# ---------- Accuracy ----------
st.subheader("How accurate is it?")
st.write(
    "Each of the last 12 finished months (fewer if there is less history) was forecast using only the months before it. "
    "The baseline guesses that a month will end at the average of the months before it."
)
table = accuracy.copy()
for col in ("model_error", "baseline_error"):
    table[col] = table[col].map("{:.1f} pts".format)
for col in ("model_right", "baseline_right"):
    table[col] = table[col].map(format_percent)
st.dataframe(table, hide_index=True, width="stretch", column_config={
    "day": "Forecast made on the day", "model_error": "Model: average miss",
    "model_right": "Model: right about the goal", "baseline_error": "Baseline: average miss",
    "baseline_right": "Baseline: right about the goal",
})