"""Every Excel export, full and empty, opens cleanly in Excel: unique table headers,
unique table names, no merged cells, recalculation on open, no self-referencing totals."""

import io
import re
from datetime import UTC, date, datetime

import openpyxl
import pytest

from api.app.schemas.report import SummaryReport
from api.app.services import access_report as ar
from api.app.services import report_export as re_
from api.app.services import revenue_report as rr

TYPES = [{"id": 1, "name": "Mobil"}, {"id": 2, "name": "Motor"}]


def _shift(name, total):
    return {"shift_name": name, "workers": ["andi"], "counts": {"1": 1, "2": 2},
            "amounts": {"1": total - 4000, "2": 4000}, "total": total}


def _daily(gates):
    return {"year": 2026, "month": 12, "vehicle_types": TYPES, "gates": gates,
            "membership": {"days": [{"date": "2026-12-01", "count": 1, "total": 75000}],
                           "count": 1, "total": 75000}}


GATE = {"id": 7, "name": "Pos 'Depan'", "counts": {"1": 2, "2": 4},
        "amounts": {"1": 12000, "2": 8000}, "total": 20000,
        "days": [{"date": "2026-12-01", "total": 20000,
                  "shifts": [_shift("Pagi", 10000), _shift("Malam", 10000)]}]}


def _yearly(gates):
    months = [{"month": m, "total": 20000 if gates else 0, "tax": 2000 if gates else 0,
               "by_gate": {"7": {"total": 20000, "counts": {"1": 2}}} if gates else {}}
              for m in range(1, 13)]
    return {"year": 2026, "tax_percent": 10.0, "vehicle_types": TYPES, "gates": gates,
            "months": months, "total": 240000 if gates else 0, "tax": 24000 if gates else 0}


ACCESS_ROW = {"ticket": "A1", "is_member": False, "member_name": None, "plate_number": "B1",
              "vehicle_type": "Mobil", "gate_in": "GIN", "gate_out": "GOUT", "fee": 5000,
              "entry_time": datetime(2026, 12, 1, 1, tzinfo=UTC),
              "exit_time": datetime(2026, 12, 1, 2, tzinfo=UTC)}

PAYMENT = {"receipt_no": "MBR-1", "paid_at": "2026-12-01T09:00:00", "member_name": "Budi",
           "card_number": "0042", "plate_number": "B1", "vehicle_type": "Mobil", "months": 1,
           "period_from": "2026-12-01", "period_to": "2026-12-31", "operator_name": "andi",
           "is_void": False, "void_reason": None, "amount": 75000}

SUMMARY = SummaryReport(total_transactions=3, total_revenue=9000, cash_revenue=9000,
                        emoney_revenue=0, rfid_revenue=0, total_vehicles=3, average_fee=3000,
                        active_transactions=0, completed_transactions=3)

D1, D2 = date(2026, 12, 1), date(2026, 12, 31)
CASES = {
    "summary": lambda: re_.export_summary_xlsx(SUMMARY, "Site", D1, D2),
    "payments": lambda: re_.export_member_payments_xlsx([PAYMENT], "Site", D1, D2),
    "payments_empty": lambda: re_.export_member_payments_xlsx([], "Site", D1, D2),
    "access": lambda: ar.access_log_xlsx({"items": [ACCESS_ROW]}, "Log — Periode x"),
    "access_empty": lambda: ar.access_log_xlsx({"items": []}, "Log"),
    "daily": lambda: rr.daily_xlsx(_daily([GATE]), "Site"),
    "daily_empty": lambda: rr.daily_xlsx(_daily([]), "Site"),
    "yearly": lambda: rr.yearly_xlsx(_yearly([{"id": 7, "name": "Pos Depan"}]), "Site"),
    "yearly_empty": lambda: rr.yearly_xlsx(_yearly([]), "Site"),
}


@pytest.mark.parametrize("name", CASES)
def test_export_is_excel_clean(name):
    wb = openpyxl.load_workbook(io.BytesIO(CASES[name]()))
    assert wb.calculation.fullCalcOnLoad
    names = []
    for ws in wb.worksheets:
        assert not ws.merged_cells.ranges, ws.title
        for table in ws.tables.values():
            names.append(table.displayName.lower())
            assert re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table.displayName)
            header = [c.value for c in ws[table.ref][0]]
            assert all(isinstance(h, str) and h for h in header), header
            assert len(set(header)) == len(header), header
        for row in ws.iter_rows():
            for cell in row:
                v = cell.value
                # A total never sums a range that contains its own cell.
                if isinstance(v, str) and v.startswith("="):
                    for c1, r1, c2, r2 in re.findall(r"(?<!!)\b([A-Z]+)(\d+):([A-Z]+)(\d+)", v):
                        if c1 == c2 == cell.column_letter:
                            assert not int(r1) <= cell.row <= int(r2), (ws.title, cell.coordinate, v)
    assert len(names) == len(set(names))


def test_daily_leads_with_summary_linked_to_booth_totals():
    wb = openpyxl.load_workbook(io.BytesIO(rr.daily_xlsx(_daily([GATE]), "Site")))
    assert wb.sheetnames[0] == "Ringkasan"
    assert wb["Ringkasan"].protection.sheet
    links = [c.value for row in wb["Ringkasan"].iter_rows() for c in row
             if isinstance(c.value, str) and "'Pos ''Depan'''!" in c.value]
    assert links
