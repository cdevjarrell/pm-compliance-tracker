"""Excel export: the same report as the  browser app, laid out like the plant's workbook.

Sheets: Dashboard (year to date, m onthly detail with a chart, year to date by cell),
then one sheet per month with data, named like the workbook ("Oct '26).
Cells hold values, not formulas, so the file is a snapshot of the app on the day it was made.
"""

from datetime import date
from io import BytesIO

from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from pmtracker.report import(
    GOAL,
    STATUS_FILLS,
    month_results,
    month_sheet,
    monthly_detail,
    round_percent,
    status_for,
    year_to_date,
    ytd_by_cell,
)
from pmtracker.settings import MONTH_NAMES

PERCENT = "0%"
SIGNED_PERCENT = "+0%;-0%;0%"
BOLD = Font(bold=True)
TITLE = Font(bold=True, size=14)
HEADER_FILL = PatternFill("solid", fgColor="DDEBF7")
GRAY = Font(color="808080")

def color(cell, status):
    """Fill a cell green, yellow, or red for its status. Other statuses stay plain."""
    if status in STATUS_FILLS:
        cell.fill = PatternFill("solid", fgColor=STATUS_FILLS[status])

def sheet_name(month):
    """'2026-10' -> "Oct '26" the same as the workbook tabs."""
    return f"{MONTH_NAMES[int(month[5:]) - 1]} '{month[2:4]}"

def write_header(ws, row, labels):
    for col, label in enumerate(labels, start=1):
        cell = ws.cell(row=row, column=col, value=label)
        cell.font = BOLD
        cell.fill = HEADER_FILL


def set_widths(ws, first=14, rest=13):
    ws.column_dimensions["A"].width = first
    for col in range(2, ws.max_column + 1):
        ws.column_dimensions[get_column_letter(col)].width = rest

def write_dashboard(ws, conn, year, today, scope, cells):
    ws["A1"] = f"{year} Maintenance Preventive Maintenance Report"
    ws["A1"].font = TITLE
    ws["A2"] = f"PM completion against goal, by month and by cell. Made {today:%m/%d/%Y}."
    
    # Year to date
    ws["A4"] = "YEAR TO DATE (finished months only)"
    ws["A4"].font = BOLD
    write_header(ws, 5, ["Basis", "% Complete", "Goal", "vs Goal", "Months"])
    ytd = year_to_date(conn, year, today, scope)
    for row, (label, key) in enumerate([("Average of months (official)", "average"), ("Pooled", "pooled")], start=6):
        ws.cell(row=row, column=1, value=label)
        if ytd:
            value = round_percent(ytd[key])
            ws.cell(row=row, column=2, value=value).number_format = PERCENT
            ws.cell(row=row, column=4, value=round_percent(value - GOAL)).number_format = SIGNED_PERCENT
            ws.cell(row=row, column=5, value=len(ytd["months"]))
        ws.cell(row=row, column=3, value=GOAL).number_format = PERCENT
    
    # Monthly Detail
    ws["A9"] = "MONTHLY DETAIL"
    ws["A9"].font = BOLD
    write_header(ws, 10, ["Month", "Scheduled", "Completed", "% Complete", "Goal", "vs Goal", "Status"])
    detail = monthly_detail(conn, year, today, scope)
    for i, r in enumerate(detail.itertuples(), start=11):
        ws.cell(row=i, column=1, value=MONTH_NAMES[int(r.month[5:]) - 1])
        ws.cell(row=i, column=2, value=r.scheduled)
        ws.cell(row=i, column=3, value=r.completed)
        if r.percent == r.percent:  # Skip NaN (month not finished)
            ws.cell(row=i, column=4, value=r.percent).number_format = PERCENT
            ws.cell(row=i, column=6, value=r.vs_goal).number_format = SIGNED_PERCENT
        ws.cell(row=i, column=5, value=GOAL).number_format = PERCENT
        color(ws.cell(row=i, column=7, value=r.status), r.status)
    
    chart = LineChart()
    chart.title = "Monthly PM Completion Against Goal"
    chart.height, chart.width = 7.5, 16
    chart.add_data(Reference(ws, min_col=4, max_col=5, min_row=10, max_row=22), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=11, max_row=22))
    reported = detail["percent"].dropna()
    low = min(0.80, float(reported.min()) - 0.05) if len(reported) else 0.80  # Never cut off a bad month
    chart.y_axis.scaling.min = max(round(low, 2), 0)
    chart.y_axis.scaling.max = 1.0
    chart.y_axis.majorUnit = 0.05
    chart.y_axis.number_format = PERCENT
    chart.x_axis.delete = False  # Openpyxl hides axes unless told not to
    chart.y_axis.delete = False
    for series in chart.series:
        series.smooth = False  # Straight lines between months; a curve would invent in-between values
    goal_line = chart.series[1].graphicalProperties.line
    goal_line.solidFill = "B22222"
    goal_line.dashStyle = "dash"
    ws.add_chart(chart, "I9")
    
    # Year to date by cell
    ws["A25"] = "YEAR TO DATE BY CELL (finished months only)"
    ws["A25"].font = BOLD
    write_header(ws, 26, ["Cell", "Scheduled", "Completed", "% Complete", "Goal", "Months Tracked"])
    by_cell = ytd_by_cell(conn, year, today, scope, cells)
    for i, r in enumerate(by_cell.itertuples(), start=27):
        ws.cell(row=i, column=1, value=r.cell)
        ws.cell(row=i, column=2, value=r.scheduled)
        ws.cell(row=i, column=3, value=r.completed)
        if r.percent == r.percent and r.percent is not None:
            cell = ws.cell(row=i, column=4, value=round_percent(r.percent))
            cell.number_format = PERCENT
            color(cell, status_for(r.percent))
        ws.cell(row=i, column=5, value=GOAL).number_format = PERCENT
        ws.cell(row=i, column=6, value=r.months_tracked)
    total_row = 27 + len(by_cell)
    ws.cell(row=total_row, column=1, value="TOTAL").font = BOLD
    scheduled, completed = int(by_cell["scheduled"].sum()), int(by_cell["completed"].sum())
    ws.cell(row=total_row, column=2, value=scheduled).font = BOLD
    ws.cell(row=total_row, column=3, value=completed).font = BOLD
    if scheduled:
        ws.cell(row=total_row, column=4, value=round_percent(completed / scheduled)).number_format = PERCENT
    set_widths(ws, first=28)
    ws.column_dimensions["F"].width = 16  # Months Tracked

def write_month(ws, conn, month, today, scope, cells):
    table, summary = month_sheet(conn, month, scope, cells)
    in_progress = month >= f"{today.year}-{today.month:02d}"
    ws["A1"] = f"{MONTH_NAMES[int(month[5:]) - 1]} {month[:4]} PM Status" + (" (in progress)" if in_progress else "")
    ws["A1"].font = TITLE
    ws["A2"] = "Preventive maintenance completion by cell, PM frequency, and week"
    
    ws["A4"] = "MONTH SUMMARY"
    ws["A4"].font = BOLD
    write_header(ws, 5, ["", "Scheduled", "Completed", "% Complete", "Goal", "vs Goal"])
    ws.cell(row=6, column=2, value=summary["scheduled"])
    ws.cell(row=6, column=3, value=summary["completed"])
    if summary["percent"] is not None:
        ws.cell(row=6, column=4, value=summary["percent"]).number_format = PERCENT
        ws.cell(row=6, column=6, value=round_percent(summary["percent"] - GOAL)).number_format = SIGNED_PERCENT
    ws.cell(row=6, column=5, value=GOAL).number_format = PERCENT
    
    first = 8
    write_header(ws, first, list(table.columns))
    for i, values in enumerate(table.itertuples(index=False), start=first + 1):
        label, metric = values[0], values[1]
        ws.cell(row=i, column=1, value=label if metric == "Scheduled" else None)
        ws.cell(row=i, column=2, value=metric)
        for col, value in enumerate(values[2:], start=3):
            if value is None or value != value:
                continue
            cell = ws.cell(row=i, column=col, value=value)
            if metric == "% Complete":
                cell.number_format = PERCENT
                if not in_progress and not label.endswith("(not tracked)"):
                    color(cell, status_for(value))
        if label == "TOTAL":
            for col in range(1, len(table.columns) + 1):
                ws.cell(row=i, column=col).font = BOLD
        elif label.endswith("(not tracked)"):
            for col in range(1, len(table.columns) + 1):
                ws.cell(row=i, column=col).font = GRAY
    ws.freeze_panes = ws.cell(row=first + 1, column=3)
    set_widths(ws, first=20, rest=10)
    ws.column_dimensions["B"].width = 13  # Metric

def build_workbook(conn, year, today=None, scope=None, cells=()):
    """Build the report for one year and return the .xlsx file as bytes (for a download button)."""
    today = today or date.today()
    wb = Workbook()
    wb.active.title = "Dashboard"  # Name it before writing, so the chart points at the right sheet
    write_dashboard(wb.active, conn, year, today, scope, cells)
    for month in month_results(conn, year, scope)["month"]:
        write_month(wb.create_sheet(sheet_name(month)), conn, month, today, scope, cells)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()