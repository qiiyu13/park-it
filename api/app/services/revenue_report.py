"""Revenue report: unit counts and takings per exit booth, day, shift and vehicle type.

Daily view = one month, rows date x shift with the workers on duty.
Yearly view = months x exit booths, plus the parking tax (setting
``parking_tax_percent``) and month-on-month visits for analysis.

A night shift that crosses midnight (22:00-06:00) counts toward the day it
started, so 02:00 on the 2nd lands on the 1st, Malam.

Member fees (member_payments) are reported beside parking, never inside it:
the per-gate/vehicle-type totals and the parking tax stay parking-only.
"""

import calendar
import io
from datetime import date, timedelta

from sqlalchemy import Date, Time, and_, case, cast, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.models import (
    Gate,
    MemberPayment,
    ParkingTransaction,
    Setting,
    Shift,
    User,
    VehicleType,
)
from api.app.models.worker_session import WorkerSession
from shared.config import get_settings

NO_TYPE = 0  # vehicle_type_id missing on old rows


async def _tax_percent(db: AsyncSession) -> float:
    raw = await db.scalar(select(Setting.value).where(Setting.key == "parking_tax_percent"))
    try:
        return max(0.0, float(str(raw).replace(",", ".")))
    except (TypeError, ValueError):
        return 0.0


async def _rows(db: AsyncSession, first: date, last: date) -> list[tuple]:
    """(gate_id, shift_date, shift_id, vehicle_type_id, count, amount) for paid exits."""
    tz = get_settings().app_timezone
    local = func.timezone(tz, ParkingTransaction.exit_time)
    local_day = cast(local, Date)
    shift_day = case(
        (
            and_(Shift.start_time > Shift.end_time, cast(local, Time) < Shift.end_time),
            local_day - 1,
        ),
        else_=local_day,
    ).label("shift_day")
    vt = func.coalesce(ParkingTransaction.vehicle_type_id, literal_column(str(NO_TYPE)))
    # One day of margin each side for night shifts, then filter on shift_day.
    lo = first - timedelta(days=1)
    hi = last + timedelta(days=2)
    q = (
        select(
            ParkingTransaction.gate_out_id,
            shift_day,
            ParkingTransaction.shift_id,
            vt,
            func.count(ParkingTransaction.id),
            func.coalesce(func.sum(ParkingTransaction.fee), 0),
        )
        .outerjoin(Shift, Shift.id == ParkingTransaction.shift_id)
        .where(
            ParkingTransaction.status == "COMPLETED",
            local_day >= lo,
            local_day < hi,
        )
        .group_by(
            ParkingTransaction.gate_out_id,
            shift_day,
            ParkingTransaction.shift_id,
            vt,
        )
    )
    return [r for r in (await db.execute(q)).all() if first <= r[1] <= last]


async def membership_by_day(db: AsyncSession, first: date, last: date) -> dict[date, tuple]:
    """{local payment date: (count, amount)} for non-void member payments, both ends inclusive."""
    day = cast(func.timezone(get_settings().app_timezone, MemberPayment.created_at), Date)
    q = (
        select(day, func.count(MemberPayment.id), func.coalesce(func.sum(MemberPayment.amount), 0))
        .where(MemberPayment.is_void.is_(False), day >= first, day <= last)
        .group_by(day)
    )
    return {d: (n, int(amount)) for d, n, amount in (await db.execute(q)).all()}


async def _vehicle_types(db: AsyncSession, rows: list[tuple]) -> list[dict]:
    types = [{"id": vt.id, "name": vt.name} for vt in (await db.execute(
        select(VehicleType).order_by(VehicleType.id)
    )).scalars()]
    if any(r[3] == NO_TYPE for r in rows):
        types.append({"id": NO_TYPE, "name": "Lainnya"})
    return types


async def _gates(db: AsyncSession, rows: list[tuple], gate_out_id: int | None) -> list[dict]:
    used = {r[0] for r in rows}
    gates = (await db.execute(
        select(Gate).where(Gate.direction == "OUT").order_by(Gate.id)
    )).scalars()
    out = [
        {"id": g.id, "name": g.name}
        for g in gates
        if (g.is_active or g.id in used) and (gate_out_id is None or g.id == gate_out_id)
    ]
    return out


def _bucket() -> dict:
    return {"counts": {}, "amounts": {}, "count": 0, "total": 0}


def _add(bucket: dict, vt: int, count: int, amount: int) -> None:
    key = str(vt)
    bucket["counts"][key] = bucket["counts"].get(key, 0) + count
    bucket["amounts"][key] = bucket["amounts"].get(key, 0) + amount
    bucket["count"] += count
    bucket["total"] += amount


async def daily_report(db: AsyncSession, year: int, month: int, gate_out_id: int | None = None) -> dict:
    """Every day x shift of the month for each exit booth, with workers on duty."""
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    rows = await _rows(db, first, last)
    if gate_out_id is not None:
        rows = [r for r in rows if r[0] == gate_out_id]

    shifts = list((await db.execute(
        select(Shift).where(Shift.is_active.is_(True)).order_by(Shift.start_time)
    )).scalars())
    shift_names = {s.id: s.name for s in shifts}
    shift_ids: list[int | None] = [s.id for s in shifts]
    if any(r[2] is None or r[2] not in shift_names for r in rows):
        shift_ids.append(None)  # paid while no shift was configured

    workers: dict[tuple, list[str]] = {}
    for gate_id, day, shift_id, name in (await db.execute(
        select(
            WorkerSession.gate_id,
            WorkerSession.date,
            WorkerSession.shift_id,
            func.coalesce(User.full_name, User.username),
        )
        .join(User, User.id == WorkerSession.worker_id)
        .where(WorkerSession.date >= first, WorkerSession.date <= last)
        .order_by(WorkerSession.started_at)
    )).all():
        names = workers.setdefault((gate_id, day, shift_id), [])
        if name not in names:
            names.append(name)

    gates = await _gates(db, rows, gate_out_id)
    cells: dict[tuple, dict] = {}
    for gate_id, day, shift_id, vt, count, amount in rows:
        sid = shift_id if shift_id in shift_names else None
        _add(cells.setdefault((gate_id, day, sid), _bucket()), vt, count, int(amount))

    grand = _bucket()
    for gate in gates:
        gate.update(_bucket())
        gate["days"] = []
        for d in range(last.day):
            day = first + timedelta(days=d)
            day_bucket = _bucket()
            day_shifts = []
            for sid in shift_ids:
                cell = cells.get((gate["id"], day, sid), _bucket())
                for vt, n in cell["counts"].items():
                    _add(day_bucket, int(vt), n, cell["amounts"][vt])
                    _add(gate, int(vt), n, cell["amounts"][vt])
                    _add(grand, int(vt), n, cell["amounts"][vt])
                day_shifts.append({
                    "shift_id": sid,
                    "shift_name": shift_names.get(sid, "-"),
                    "workers": workers.get((gate["id"], day, sid), []),
                    **cell,
                })
            gate["days"].append({"date": day.isoformat(), "shifts": day_shifts, **day_bucket})
    paid = await membership_by_day(db, first, last)
    member_days = []
    for d in range(last.day):
        day = first + timedelta(days=d)
        count, amount = paid.get(day, (0, 0))
        member_days.append({"date": day.isoformat(), "count": count, "total": amount})
    return {
        "year": year,
        "month": month,
        "vehicle_types": await _vehicle_types(db, rows),
        "gates": gates,
        # Separate from parking (gate/type totals) and outside the parking tax.
        "membership": {
            "days": member_days,
            "count": sum(d["count"] for d in member_days),
            "total": sum(d["total"] for d in member_days),
        },
        **grand,
    }


async def yearly_report(db: AsyncSession, year: int) -> dict:
    """Months x exit booths with takings, visits per vehicle type and parking tax."""
    rows = await _rows(db, date(year, 1, 1), date(year, 12, 31))
    tax_pct = await _tax_percent(db)
    gates = await _gates(db, rows, None)
    months = [{"month": m, "by_gate": {str(g["id"]): _bucket() for g in gates}, **_bucket()}
              for m in range(1, 13)]
    for gate_id, day, _shift, vt, count, amount in rows:
        month = months[day.month - 1]
        _add(month, vt, count, int(amount))
        _add(month["by_gate"].setdefault(str(gate_id), _bucket()), vt, count, int(amount))
    grand = _bucket()
    for month in months:
        month["tax"] = round(month["total"] * tax_pct / 100)
        for vt, n in month["counts"].items():
            _add(grand, int(vt), n, month["amounts"][vt])
    return {
        "year": year,
        "tax_percent": tax_pct,
        "vehicle_types": await _vehicle_types(db, rows),
        "gates": gates,
        "months": months,
        "tax": sum(m["tax"] for m in months),
        **grand,
    }


MONTHS_ID = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
             "Agustus", "September", "Oktober", "November", "Desember"]


def _sheet_title(name: str, used: set[str]) -> str:
    base = "".join(c for c in name if c not in "[]:*?/\\")[:28] or "Pos"
    title, n = base, 2
    while title in used:
        title, n = f"{base} {n}", n + 1
    used.add(title)
    return title


def daily_xlsx(report: dict, site_name: str) -> bytes:
    """One sheet per exit booth: date x shift rows, units and Rp per vehicle type."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    bold = Font(bold=True)
    wb = Workbook()
    wb.remove(wb.active)
    types = report["vehicle_types"]
    period = f"{MONTHS_ID[report['month'] - 1]} {report['year']}"
    used: set[str] = set()
    for gate in report["gates"] or [{"name": "Tidak ada pos keluar", "days": [], **_bucket()}]:
        ws = wb.create_sheet(_sheet_title(gate["name"], used))
        ws.append([f"LAPORAN PENDAPATAN {gate['name'].upper()} — {period.upper()}"])
        ws.append([site_name])
        ws.append([])
        n = len(types)
        ws.append(["Tanggal", "Shift", "Petugas", "Jumlah unit", *[""] * (n - 1),
                   "Pendapatan (Rp)", *[""] * (n - 1), "Jumlah", "Total harian"])
        ws.append(["", "", "", *[t["name"] for t in types], *[t["name"] for t in types], "", ""])
        for row in (4, 5):
            for cell in ws[row]:
                cell.font = bold
                cell.alignment = Alignment(horizontal="center")
        if n > 1:
            ws.merge_cells(start_row=4, start_column=4, end_row=4, end_column=3 + n)
            ws.merge_cells(start_row=4, start_column=4 + n, end_row=4, end_column=3 + 2 * n)
        for day in gate["days"]:
            for i, s in enumerate(day["shifts"]):
                last = i == len(day["shifts"]) - 1
                ws.append([
                    date.fromisoformat(day["date"]) if i == 0 else None,
                    s["shift_name"],
                    ", ".join(s["workers"]),
                    *[s["counts"].get(str(t["id"]), 0) for t in types],
                    *[s["amounts"].get(str(t["id"]), 0) for t in types],
                    s["total"],
                    day["total"] if last else None,
                ])
                ws.cell(ws.max_row, 1).number_format = "DD/MM/YYYY"
        ws.append([
            "JUMLAH", "", "",
            *[gate["counts"].get(str(t["id"]), 0) for t in types],
            *[gate["amounts"].get(str(t["id"]), 0) for t in types],
            gate["total"], gate["total"],
        ])
        for cell in ws[ws.max_row]:
            cell.font = bold
        for row in ws.iter_rows(min_row=6, min_col=4 + n):
            for cell in row:
                cell.number_format = "#,##0"
        ws["A1"].font = Font(bold=True, size=13)
        ws.column_dimensions["A"].width = 12
        ws.column_dimensions["C"].width = 22
    membership = report.get("membership")
    if membership:
        ws = wb.create_sheet(_sheet_title("Iuran Member", used))
        ws.append([f"IURAN MEMBER — {period.upper()}"])
        ws.append([site_name])
        ws.append([])
        ws.append(["Tanggal", "Jumlah bayar", "Iuran member (Rp)"])
        for cell in ws[4]:
            cell.font = bold
        for day in membership["days"]:
            ws.append([date.fromisoformat(day["date"]), day["count"], day["total"]])
            ws.cell(ws.max_row, 1).number_format = "DD/MM/YYYY"
            ws.cell(ws.max_row, 3).number_format = "#,##0"
        ws.append(["JUMLAH", membership["count"], membership["total"]])
        ws.cell(ws.max_row, 3).number_format = "#,##0"
        for cell in ws[ws.max_row]:
            cell.font = bold
        ws["A1"].font = Font(bold=True, size=13)
        ws.column_dimensions["A"].width = 12
        ws.column_dimensions["C"].width = 18
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def yearly_xlsx(report: dict, site_name: str) -> bytes:
    """Rekap: months x exit booths + total + tax; Kunjungan: units per month and type."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    bold = Font(bold=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Rekap"
    gates = report["gates"]
    tax = report["tax_percent"]
    ws.append([f"PENDAPATAN PARKIR dan PAJAK {report['year']}"])
    ws.append([site_name])
    ws.append([])
    ws.append(["Bulan", *[g["name"] for g in gates], "Total Pendapatan Parkir",
               f"Pajak ({tax:g}%)", "Setelah Pajak"])
    for cell in ws[4]:
        cell.font = bold
    for m in report["months"]:
        ws.append([
            MONTHS_ID[m["month"] - 1].upper(),
            *[m["by_gate"].get(str(g["id"]), {}).get("total", 0) for g in gates],
            m["total"], m["tax"], m["total"] - m["tax"],
        ])
    ws.append([
        "JUMLAH",
        *[sum(m["by_gate"].get(str(g["id"]), {}).get("total", 0) for m in report["months"])
          for g in gates],
        report["total"], report["tax"], report["total"] - report["tax"],
    ])
    for cell in ws[ws.max_row]:
        cell.font = bold
    for row in ws.iter_rows(min_row=5, min_col=2):
        for cell in row:
            cell.number_format = "#,##0"
    ws["A1"].font = Font(bold=True, size=13)
    ws.column_dimensions["A"].width = 14

    # Visits per booth and vehicle type, month by month (the "analisis" sheet).
    vs = wb.create_sheet("Kunjungan")
    types = report["vehicle_types"]
    vs.append([f"KUNJUNGAN (UNIT) {report['year']}"])
    vs.append([])
    vs.append(["Pos Keluar", "Jenis", *[MONTHS_ID[i][:3] for i in range(12)], "Jumlah"])
    for cell in vs[3]:
        cell.font = bold
    for g in gates:
        for t in types:
            counts = [m["by_gate"].get(str(g["id"]), {}).get("counts", {}).get(str(t["id"]), 0)
                      for m in report["months"]]
            vs.append([g["name"], t["name"], *counts, sum(counts)])
    vs["A1"].font = Font(bold=True, size=13)
    vs.column_dimensions["A"].width = 20
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
