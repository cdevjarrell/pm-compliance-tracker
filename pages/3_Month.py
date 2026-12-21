"""Month view: one month by cell, PM frequenchy and week, like a month sheet in the workbook."""

from datetime import date
from pathlib import Path

import streamlit as st

from pmtracker.database import connect
from pmtracker.report import GOAL, format_percent, month_results, month_sheet, percent_css, round_percent
from pmtracker.settings import MONTH_NAMES, load_assets, load_scope

DB_Path = Path("pm_tracker.db")

st.set_page_config(page_title="Month View", layout="wide")
st.title("Month View")

if not DB_Path.exists():
    st.info("No data yet. Import exports with the command line first, then refresh this page.")
    st.stop()

today = date.today()
year = int(st.sidebar.number_input("year", min_value=2020, max_value=2100, value=today.year, step=1))

conn = connect(DB_Path)
scope = load_scope()
months = list(month_results(conn, year, scope)["month"])
if not months:
    conn.close()
    st.write(f"No work orders for {year}.")
    st.stop()

month = st.sidebar.selectbox(
    "Month",
    months,
    index=len(months) - 1,
    format_func=lambda m: f"{MONTH_NAMES[int(m[5:]) - 1]} {m[:4]}",
)
table, summary = month_sheet(conn, month, scope, load_assets()["cell"].unique())
conn.close()

# ---------- Month Summary ----------
in_progress = month >= f"{today.year}-{today.month:02d}"
st.subheader(f"{MONTH_NAMES[int(month[5:]) - 1]} {month[:4]}" + (" (in progress)" if in_progress else ""))
a, b, c = st.columns(3)
a.metric("Scheduled", summary["scheduled"])
b.metric("Completed", summary["completed"])
if summary["percent"] is None:
    c.metric("% Complete", "")
elif in_progress:
    c.metric("% Complete", format_percent(summary["percent"]), "so far", delta_color="off")
else:
    gap = format_percent(round_percent(summary["percent"]) - GOAL, signed=True)
    c.metric("% Complete", format_percent(summary["percent"]), f"{gap} vs goal")

# ---------- Cell Detail ----------
st.subheader("by cell, frequency and week")

def as_text(value, metric):
    """Counts as whole numbers, percent rows as whole percents, blanks left blank."""
    if value is None or value != value:  # value != value is only true for NaN
        return ""
    return format_percent(value) if metric == "% Complete" else str(int(value))

shown = table.copy()
for col in shown.columns[2:]:
    shown[col] = [as_text(v, m) for v, m in zip(shown[col], shown["Metric"])]
shown.loc[shown["Metric"] != "Scheduled", "Cell"] = ""  # Name each cell once, like the sheet

def row_style(row):
    source = table.loc[row.name]
    if source["Cell"].endswith("(not tracked)"):
        return  ["color: gray"] * len(row)
    styles = ["font-weight: 700; " if source["Cell"] == "TOTAL" else ""] * len(row)
    if source["Metric"] == "% Complete" and not in_progress:
        styles[2:] = [css + percent_css(value) for css, value in zip(styles[2:], source.iloc[2:])]
    return styles

st.dataframe(shown.style.apply(row_style, axis=1), hide_index=True, width="stretch", height=640)
st.caption(
    "Gray cells are turned off for this month in Settings and are left out of TOTAL. "
    "Colors: green 95% and up, yellow 75% to 94%, red below 75%. Finished months only. "
    "Check shows Week Total minus Total PMs and is blank when they agree."
)