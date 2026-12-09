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
import math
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
        # Half-up, same as Excel ROUND() in the exported Rekap sheet.
        month["tax"] = math.floor(month["total"] * tax_pct / 100 + 0.5)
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
    """Ringkasan first (formulas pointing at each booth's totals), then one data sheet
    per exit booth (date x shift rows, units and Rp per vehicle type) and Iuran Member."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment

    from api.app.services.xlsx_style import (
        COUNT,
        MONEY,
        col,
        finish,
        kpi_fill,
        protect,
        save,
        sheet_ref,
        subtotal,
        title_block,
    )

    wb = Workbook()
    summary = wb.active
    summary.title = "Ringkasan"
    types = report["vehicle_types"]
    n = len(types)
    period = f"{MONTHS_ID[report['month'] - 1]} {report['year']}"
    used: set[str] = {"Ringkasan"}
    gate_totals = []  # (gate name, sheet, total row)
    rp0, sum_col, day_col = 4 + n, 4 + 2 * n, 5 + 2 * n
    for gate in report["gates"] or [{"name": "Tidak ada pos keluar", "days": [], **_bucket()}]:
        ws = wb.create_sheet(_sheet_title(gate["name"], used))
        start = title_block(ws, f"Laporan pendapatan {gate['name']}", site_name, f"Periode {period}")
        h1, h2 = start + 1, start + 2
        # Group band (Center Across Selection, no merges) above unique table headers.
        ws.append([None, None, None, "Jumlah unit", *[None] * (n - 1),
                   "Pendapatan (Rp)", *[None] * (n - 1), None, None])
        ws.append(["Tanggal", "Shift", "Petugas", *[f"{t['name']} (unit)" for t in types],
                   *[f"{t['name']} (Rp)" for t in types], "Jumlah (Rp)", "Total harian (Rp)"])
        for day in gate["days"]:
            first_shift = ws.max_row + 1
            for i, sh in enumerate(day["shifts"]):
                r = ws.max_row + 1
                last = i == len(day["shifts"]) - 1
                ws.append([
                    date.fromisoformat(day["date"]),  # every row, so filter/sort keep the date
                    sh["shift_name"],
                    ", ".join(sh["workers"]) or None,
                    *[sh["counts"].get(str(t["id"]), 0) for t in types],
                    *[sh["amounts"].get(str(t["id"]), 0) for t in types],
                    f"=SUM({col(rp0)}{r}:{col(rp0 + n - 1)}{r})",
                    f"=SUM({col(sum_col)}{first_shift}:{col(sum_col)}{r})" if last else None,
                ])
        first, last = h2 + 1, ws.max_row
        ws.append(["JUMLAH", None, None, *[subtotal(c, first, last) for c in range(4, day_col + 1)]])
        total_row = ws.max_row
        finish(
            ws, header_rows=(h1, h2), total_rows=(total_row,), date_cols=(1,),
            count_cols=tuple(range(4, rp0)), money_cols=tuple(range(rp0, day_col + 1)),
            widths={1: 12, 2: 12, 3: 22},
        )
        for c in range(4, sum_col):
            ws.cell(h1, c).alignment = Alignment(horizontal="centerContinuous", vertical="center")
        gate_totals.append((gate["name"], ws, total_row))

    membership = report.get("membership")
    member_total = None
    if membership:
        ws = wb.create_sheet(_sheet_title("Iuran Member", used))
        start = title_block(ws, "Iuran member", site_name, f"Periode {period}")
        ws.append(["Tanggal", "Jumlah pembayaran", "Iuran member (Rp)"])
        for day in membership["days"]:
            ws.append([date.fromisoformat(day["date"]), day["count"], day["total"]])
        first, last = start + 2, ws.max_row
        ws.append(["JUMLAH", subtotal(2, first, last), subtotal(3, first, last)])
        finish(ws, header_rows=(start + 1,), total_rows=(ws.max_row,), date_cols=(1,),
               count_cols=(2,), money_cols=(3,), widths={1: 14, 2: 14, 3: 20}, landscape=False)
        member_total = sheet_ref(ws, f"C{ws.max_row}")

    # Ringkasan: one row per booth, every number a link to that booth's JUMLAH row.
    ws = summary
    start = title_block(ws, "Ringkasan pendapatan parkir", site_name, f"Periode {period}", kpis=True)
    ws.append(["Pos keluar", *[f"{t['name']} (unit)" for t in types], "Kendaraan (unit)",
               "Pendapatan (Rp)"])
    for name, sheet, row in gate_totals:
        r = ws.max_row + 1
        ws.append([name, *[f"={sheet_ref(sheet, f'{col(c)}{row}')}" for c in range(4, rp0)],
                   f"=SUM(B{r}:{col(1 + n)}{r})" if n else 0,
                   f"={sheet_ref(sheet, f'{col(sum_col)}{row}')}"])
    first, last = start + 2, ws.max_row
    ws.append(["JUMLAH", *[subtotal(c, first, last) for c in range(2, n + 4)]])
    total = ws.max_row
    finish(ws, header_rows=(start + 1,), total_rows=(total,), count_cols=tuple(range(2, n + 3)),
           money_cols=(n + 3,), widths={1: 24}, landscape=False)
    parking, units = f"={col(n + 3)}{total}", f"={col(n + 2)}{total}"
    kpis = [("Kendaraan keluar (unit)", units, COUNT), ("Pendapatan parkir (Rp)", parking, MONEY)]
    if member_total:
        kpis += [("Iuran member (Rp)", f"={member_total}", MONEY),
                 ("Total diterima (Rp)", f"{parking}+{member_total}", MONEY)]
    kpi_fill(ws, kpis, ncols=max(n + 3, len(kpis)))
    protect(ws)
    return save(wb)


def yearly_xlsx(report: dict, site_name: str) -> bytes:
    """Rekap (summary, first): KPIs, months x exit booths, total, tax from the Pajak % input
    cell; Kunjungan (data): units per booth/type per month."""
    from openpyxl import Workbook

    from api.app.services.xlsx_style import (
        COUNT,
        MONEY,
        col,
        finish,
        kpi_fill,
        protect,
        save,
        sheet_ref,
        subtotal,
        title_block,
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Rekap"
    gates = report["gates"]
    g = len(gates)
    total_c, tax_c, net_c = g + 2, g + 3, g + 4
    start = title_block(ws, "Pendapatan parkir dan pajak", site_name, f"Tahun {report['year']}",
                        kpis=True)
    ws.append(["Bulan", *[f"{x['name']} (Rp)" for x in gates], "Total pendapatan parkir (Rp)",
               "Pajak (Rp)", "Setelah pajak (Rp)"])
    tax_cell = "$A$6"  # the Pajak % KPI: the one input on this sheet
    for m in report["months"]:
        r = ws.max_row + 1
        ws.append([
            MONTHS_ID[m["month"] - 1],
            *[m["by_gate"].get(str(x["id"]), {}).get("total", 0) for x in gates],
            f"=SUM(B{r}:{col(g + 1)}{r})" if g else 0,
            f"=ROUND({col(total_c)}{r}*{tax_cell},0)",
            f"={col(total_c)}{r}-{col(tax_c)}{r}",
        ])
    first, last = start + 2, ws.max_row
    ws.append(["JUMLAH", *[subtotal(c, first, last) for c in range(2, net_c + 1)]])
    total = ws.max_row
    finish(ws, header_rows=(start + 1,), total_rows=(total,),
           money_cols=tuple(range(2, net_c + 1)), widths={1: 14})

    # Kunjungan: visits per booth and vehicle type, month by month (the data sheet).
    vs = wb.create_sheet("Kunjungan")
    types = report["vehicle_types"]
    vstart = title_block(vs, "Kunjungan kendaraan (unit)", site_name, f"Tahun {report['year']}")
    vs.append(["Pos keluar", "Jenis", *[MONTHS_ID[i][:3] for i in range(12)], "Jumlah"])
    for x in gates:
        for t in types:
            r = vs.max_row + 1
            counts = [m["by_gate"].get(str(x["id"]), {}).get("counts", {}).get(str(t["id"]), 0)
                      for m in report["months"]]
            vs.append([x["name"], t["name"], *counts, f"=SUM(C{r}:N{r})"])
    vfirst, vlast = vstart + 2, vs.max_row
    vs.append(["JUMLAH", None, *[subtotal(c, vfirst, vlast) for c in range(3, 16)]])
    finish(vs, header_rows=(vstart + 1,), total_rows=(vs.max_row,),
           count_cols=tuple(range(3, 16)), widths={1: 20, 2: 12}, landscape=True)

    pct = report["tax_percent"]
    kpi_fill(ws, [
        ("Pajak (%)", pct / 100, "0%" if float(pct).is_integer() else "0.00%"),
        ("Pendapatan parkir (Rp)", f"={col(total_c)}{total}", MONEY),
        ("Pajak (Rp)", f"={col(tax_c)}{total}", MONEY),
        ("Setelah pajak (Rp)", f"={col(net_c)}{total}", MONEY),
        ("Kunjungan (unit)", f"={sheet_ref(vs, f'O{vs.max_row}')}", COUNT),
    ], ncols=max(net_c, 5))
    protect(ws, unlocked=("A6",))
    return save(wb)
