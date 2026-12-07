from io import BytesIO

from openpyxl import load_workbook

from pmtracker.export import build_workbook, sheet_name
from test_report import NOV_15, add_pms, conn  # noqa: F401 (conn is a pytest fixture)


def open_report(conn, **kwargs):
    return load_workbook(BytesIO(build_workbook(conn, 2026, today=NOV_15, **kwargs)))

def test_sheet_name_matches_workbook_tabs():
    assert sheet_name("2026-10") == "Oct '26"
    assert sheet_name("2027-01") == "Jan '27"

def test_workbook_has_dashboard_and_one_sheet_per_month(conn):
    add_pms(conn, "2026-09", "4400.4", 10, 10)
    add_pms(conn, "2026-10", "4400.4", 10, 9)
    wb = open_report(conn)
    assert wb.sheetnames == ["Dashboard", "Sep '26", "Oct '26"]

def test_dashboard_values_match_the_app(conn):
    add_pms(conn, "2026-09", "4400.4", 100, 100)  # 100%
    add_pms(conn, "2026-10", "4400.4", 200, 189)  # 94.5% show as 95%
    ws = open_report(conn)["Dashboard"]
    assert ws["B6"].value == 0.97  # Average of months: (100% + 94.5%) / 2 = 97.25%
    assert ws["B7"].value == 0.96  # pooled: 289 / 300 = 96.3%
    rows = {r[0]: r for r in ws.iter_rows(min_row=11, max_row=22, values_only=True)}
    assert rows["Oct"][1:4] == (200, 189, 0.95)
    assert rows["Oct"][6] == "On target"
    assert rows["Nov"][6] == "No data"
    assert ws["B6"].number_format == "0%"  # Whole percents in Excel, too

def test_month_sheet_total_leaves_out_untracked_cells(conn):
    add_pms(conn, "2026-10", "4400.4", 10, 10)
    add_pms(conn, "2026-10", "2200.1", 10, 0)
    scope = {("2026-10", "2200.1"): False}
    ws = open_report(conn, scope=scope)["Oct '26"]
    assert (ws["B6"].value, ws["C6"].value, ws["D6"].value) == (10, 10, 1.0)
    labels = [r[0] for r in ws.iter_rows(min_row=9, values_only=True) if r[0]]
    assert labels == ["2200.1 (not tracked)", "4400.4", "TOTAL"]

def test_chart_points_at_the_dashboard_sheet(conn):
    add_pms(conn, "2026-10", "4400.4", 10, 10)
    ws = open_report(conn)["Dashboard"]
    chart = ws._charts[0]
    assert chart.series[0].val.numRef.f.startswith("'Dashboard'!")