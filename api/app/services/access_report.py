"""Access reports (Compass "Laporan Aktivitas / Log Akses Pintu", "Log Tamu /
Member", "Foto Akses Kendaraan"): who went through which gate, and when.

An entry gate is matched on entry_time (still-parked vehicles included), an
exit gate on exit_time. A visit is a member visit when it carries a member
card or member id; everything else is a guest (tamu).
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from api.app.models import Gate, Member, ParkingTransaction, VehicleType
from shared.config import get_settings

IS_MEMBER = or_(ParkingTransaction.member_id.isnot(None), ParkingTransaction.card_number.isnot(None))


def _window(gate: Gate | None, start: datetime, end: datetime):
    tx = ParkingTransaction
    entered = and_(tx.entry_time >= start, tx.entry_time < end)
    exited = and_(tx.exit_time >= start, tx.exit_time < end)
    if gate is None:
        return or_(entered, exited)
    if gate.direction == "IN":
        return and_(tx.gate_in_id == gate.id, entered)
    return and_(tx.gate_out_id == gate.id, exited)


async def access_log(
    db: AsyncSession,
    start: datetime,
    end: datetime,
    *,
    gate_id: int | None = None,
    kind: str = "all",
    skip: int = 0,
    limit: int = 50,
) -> dict:
    gate = await db.get(Gate, gate_id) if gate_id else None
    where = [_window(gate, start, end)]
    if kind == "member":
        where.append(IS_MEMBER)
    elif kind == "guest":
        where.append(~IS_MEMBER)

    gin, gout = aliased(Gate), aliased(Gate)
    tx = ParkingTransaction
    total = await db.scalar(select(func.count(tx.id)).where(*where))
    order = tx.exit_time if gate is not None and gate.direction == "OUT" else tx.entry_time
    rows = await db.execute(
        select(tx, gin.name, gout.name, VehicleType.name, Member.name)
        .outerjoin(gin, gin.id == tx.gate_in_id)
        .outerjoin(gout, gout.id == tx.gate_out_id)
        .outerjoin(VehicleType, VehicleType.id == tx.vehicle_type_id)
        .outerjoin(Member, Member.id == tx.member_id)
        .where(*where)
        .order_by(order.desc().nulls_last(), tx.id.desc())
        .offset(skip)
        .limit(limit)
    )
    items = [
        {
            "id": t.id,
            "ticket": t.barcode or t.card_number,
            "is_member": t.member_id is not None or t.card_number is not None,
            "member_name": member_name,
            "plate_number": t.plate_number,
            "vehicle_type": vt_name,
            "gate_in": gin_name,
            "entry_time": t.entry_time,
            "gate_out": gout_name,
            "exit_time": t.exit_time,
            "fee": t.fee,
            "status": t.status,
            "entry_snapshot_id": t.entry_snapshot_id,
            "exit_snapshot_id": t.exit_snapshot_id,
        }
        for t, gin_name, gout_name, vt_name, member_name in rows.all()
    ]
    return {"items": items, "total": total or 0, "skip": skip, "limit": limit}


async def gate_activity(db: AsyncSession, start: datetime, end: datetime) -> dict:
    """Per gate: vehicles in (entry gates) or out (exit gates), guest vs member."""
    tx = ParkingTransaction
    member = case((IS_MEMBER, 1), else_=0)
    guest = case((IS_MEMBER, 0), else_=1)
    counts: dict[int, tuple[int, int]] = {}
    for gate_col, time_col in ((tx.gate_in_id, tx.entry_time), (tx.gate_out_id, tx.exit_time)):
        for gid, guests, members in (await db.execute(
            select(gate_col, func.sum(guest), func.sum(member))
            .where(time_col >= start, time_col < end, gate_col.isnot(None))
            .group_by(gate_col)
        )).all():
            counts[gid] = (int(guests or 0), int(members or 0))
    gates = (await db.execute(select(Gate).order_by(Gate.direction, Gate.id))).scalars()
    items = []
    for g in gates:
        guests, members = counts.get(g.id, (0, 0))
        if not g.is_active and not guests + members:
            continue
        items.append({
            "gate_id": g.id, "gate_name": g.name, "gate_code": g.code, "direction": g.direction,
            "guest": guests, "member": members, "total": guests + members,
        })
    return {"items": items}


def access_log_xlsx(report: dict, title: str) -> bytes:
    from openpyxl import Workbook

    from api.app.services.xlsx_style import (
        COUNT,
        MONEY,
        finish,
        kpi_fill,
        save,
        subtotal,
        title_block,
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Log Akses"
    heading, _, period = title.partition(" — ")
    start = title_block(ws, heading, report.get("site_name") or "", period or None, kpis=True)
    ws.append(["No", "Tiket / Kartu", "Jenis", "Nama member", "Plat", "Kendaraan",
               "Gate masuk", "Jam masuk", "Gate keluar", "Jam keluar", "Tarif (Rp)"])

    tz = ZoneInfo(get_settings().app_timezone)

    def local(dt):
        return dt.astimezone(tz).replace(tzinfo=None) if dt else None

    for i, r in enumerate(report["items"], 1):
        ws.append([
            i, r["ticket"], "Member" if r["is_member"] else "Umum", r["member_name"],
            r["plate_number"], r["vehicle_type"], r["gate_in"], local(r["entry_time"]),
            r["gate_out"], local(r["exit_time"]), r["fee"],
        ])
    first, last = start + 2, ws.max_row
    vehicles = subtotal(2, first, last, 103)  # 103 = COUNTA of visible (filtered) rows
    count = vehicles[1:] if isinstance(vehicles, str) else "0"
    ws.append([None, f'="JUMLAH ("&{count}&" kendaraan)"', *[None] * 8, subtotal(11, first, last)])
    finish(ws, header_rows=(start + 1,), total_rows=(ws.max_row,), datetime_cols=(8, 10),
           money_cols=(11,), count_cols=(1,), widths={1: 6}, landscape=True)

    def kind(label: str):
        return f'=COUNTIF(C{first}:C{last},"{label}")' if last >= first else 0

    kpi_fill(ws, [
        ("Kendaraan", f"={count}", COUNT),
        ("Umum", kind("Umum"), COUNT),
        ("Member", kind("Member"), COUNT),
        ("Total tarif (Rp)", f"=K{ws.max_row}", MONEY),
    ])
    return save(wb)
