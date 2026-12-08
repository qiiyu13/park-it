"""Report routes (admin only)."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.middleware.auth import require_admin
from api.app.models.emoney_transaction import EmoneyTransaction
from api.app.models.gate import Gate
from api.app.models.lost_ticket_report import LostTicketReport
from api.app.models.parking_transaction import ParkingTransaction
from api.app.models.shift import Shift
from api.app.models.site_config import SiteConfig
from api.app.models.user import User
from api.app.models.vehicle_type import VehicleType
from api.app.schemas.report import EmoneyReport, ShiftReport, ShiftReportItem, SummaryReport
from api.app.services import access_report, revenue_report
from api.app.services.report_export import (
    export_summary_csv,
    export_summary_pdf,
    export_summary_xlsx,
)
from api.database import get_db
from shared.config import get_settings
from shared.logging import get_logger

logger = get_logger("report_routes")

router = APIRouter(prefix="/reports", tags=["Reports"])


def _local_bounds(date_from: date, date_to: date) -> tuple[datetime, datetime]:
    """Inclusive local-day bounds for a timestamptz column.

    Both endpoints of the picker are calendar days in the facility timezone;
    the upper bound is the start of the day after ``date_to`` (exclusive).
    """
    tz = ZoneInfo(get_settings().app_timezone)
    start = datetime.combine(date_from, time.min, tzinfo=tz)
    end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz)
    return start, end


@router.get("/summary/series")
async def get_summary_series(
    date_from: date = Query(...),
    date_to: date = Query(...),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> dict:
    """Chart data for the summary tab (local dates, both inclusive).

    daily: revenue (paid exits) and vehicles in/out per day, zero-filled.
    hourly: entries / paid exits per hour of day over the whole range.
    by_vehicle_type: paid exits and revenue per vehicle type.
    """
    if date_to < date_from:
        raise HTTPException(status_code=400, detail="date_to before date_from")
    if (date_to - date_from).days > 366:
        raise HTTPException(status_code=400, detail="Rentang maksimal 1 tahun")
    tz = get_settings().app_timezone
    pt = ParkingTransaction
    entry_local = func.timezone(tz, pt.entry_time)
    exit_local = func.timezone(tz, pt.exit_time)
    paid = pt.status == "COMPLETED"

    def in_range(col):
        return (func.date(col) >= date_from) & (func.date(col) <= date_to)

    entries_day = dict((await db.execute(
        select(func.date(entry_local), func.count()).where(in_range(entry_local))
        .group_by(func.date(entry_local))
    )).all())
    exits_day = {d: (n, rev or 0) for d, n, rev in (await db.execute(
        select(func.date(exit_local), func.count(), func.sum(pt.fee))
        .where(paid, in_range(exit_local)).group_by(func.date(exit_local))
    )).all()}
    daily = []
    d = date_from
    while d <= date_to:
        n_out, rev = exits_day.get(d, (0, 0))
        daily.append({"date": d.isoformat(), "revenue": int(rev), "entries": entries_day.get(d, 0), "exits": n_out})
        d += timedelta(days=1)

    hour = func.extract("hour", entry_local)
    entries_hour = {int(h): n for h, n in (await db.execute(
        select(hour, func.count()).where(in_range(entry_local)).group_by(hour)
    )).all()}
    hour_out = func.extract("hour", exit_local)
    exits_hour = {int(h): n for h, n in (await db.execute(
        select(hour_out, func.count()).where(paid, in_range(exit_local)).group_by(hour_out)
    )).all()}
    hourly = [{"hour": h, "entries": entries_hour.get(h, 0), "exits": exits_hour.get(h, 0)} for h in range(24)]

    by_type = [
        {"name": name or "Tanpa jenis", "count": n, "revenue": int(rev or 0)}
        for name, n, rev in (await db.execute(
            select(VehicleType.name, func.count(), func.sum(pt.fee))
            .select_from(pt).outerjoin(VehicleType, VehicleType.id == pt.vehicle_type_id)
            .where(paid, in_range(exit_local))
            .group_by(VehicleType.name).order_by(func.count().desc())
        )).all()
    ]
    return {"daily": daily, "hourly": hourly, "by_vehicle_type": by_type}


@router.get("/summary", response_model=SummaryReport)
async def get_summary_report(
    date_from: date = Query(...),
    date_to: date = Query(...),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> SummaryReport:
    """Get parking summary report for date range (both dates inclusive)."""
    start, end = _local_bounds(date_from, date_to)

    # Revenue belongs to the day it was paid (exit), like the shift/daily
    # reports; vehicle counts belong to the day they entered.
    def _method_sum(method: str):
        return func.coalesce(
            func.sum(case((ParkingTransaction.payment_method == method, ParkingTransaction.fee), else_=0)),
            0,
        )

    paid = (
        await db.execute(
            select(
                func.count(ParkingTransaction.id).label("completed"),
                func.coalesce(func.sum(ParkingTransaction.fee), 0).label("revenue"),
                _method_sum("CASH").label("cash"),
                _method_sum("EMONEY").label("emoney"),
                _method_sum("RFID_MEMBER").label("rfid"),
            ).where(
                ParkingTransaction.status == "COMPLETED",
                ParkingTransaction.exit_time >= start,
                ParkingTransaction.exit_time < end,
            )
        )
    ).one()
    entered = (
        await db.execute(
            select(
                func.count(ParkingTransaction.id).label("total"),
                func.count(ParkingTransaction.id)
                .filter(ParkingTransaction.status == "ACTIVE")
                .label("active"),
            ).where(
                ParkingTransaction.entry_time >= start,
                ParkingTransaction.entry_time < end,
            )
        )
    ).one()

    membership = await revenue_report.membership_by_day(db, date_from, date_to)

    total_revenue = int(paid.revenue)
    avg_fee = total_revenue / paid.completed if paid.completed else 0

    return SummaryReport(
        total_transactions=entered.total,
        total_revenue=total_revenue,
        cash_revenue=int(paid.cash),
        emoney_revenue=int(paid.emoney),
        rfid_revenue=int(paid.rfid),
        total_vehicles=entered.total,
        average_fee=round(avg_fee, 2),
        active_transactions=entered.active,
        completed_transactions=paid.completed,
        membership_revenue=sum(amount for _n, amount in membership.values()),
        membership_payments=sum(n for n, _amount in membership.values()),
    )


@router.get("/emoney", response_model=EmoneyReport)
async def get_emoney_report(
    date_from: date = Query(...),
    date_to: date = Query(...),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> EmoneyReport:
    """Get e-money report for date range (both dates inclusive)."""
    start, end = _local_bounds(date_from, date_to)

    # Total e-money transactions
    total_stmt = select(func.count(EmoneyTransaction.id)).where(
        EmoneyTransaction.created_at >= start,
        EmoneyTransaction.created_at < end,
    )
    total_result = await db.execute(total_stmt)
    total_emoney = total_result.scalar() or 0

    # Total deducted
    deducted_stmt = select(func.sum(EmoneyTransaction.amount_deducted)).where(
        EmoneyTransaction.created_at >= start,
        EmoneyTransaction.created_at < end,
    )
    deducted_result = await db.execute(deducted_stmt)
    total_deducted = deducted_result.scalar() or 0

    # Status counts
    status_stmt = select(
        EmoneyTransaction.status,
        func.count(EmoneyTransaction.id),
    ).where(
        EmoneyTransaction.created_at >= start,
        EmoneyTransaction.created_at < end,
    ).group_by(EmoneyTransaction.status)
    status_result = await db.execute(status_stmt)

    success_count = 0
    failed_count = 0
    lost_contact_count = 0
    for status, count in status_result.all():
        if status == "SUCCESS":
            success_count = count
        elif status in ("FAILED", "CORRECTION_FAILED"):
            failed_count += count
        elif status == "LOST_CONTACT":
            lost_contact_count = count

    # Settlement counts
    settled_stmt = select(func.count(EmoneyTransaction.id)).where(
        EmoneyTransaction.created_at >= start,
        EmoneyTransaction.created_at < end,
        EmoneyTransaction.settlement_batch_id.isnot(None),
    )
    settled_result = await db.execute(settled_stmt)

    unsettled_stmt = select(func.count(EmoneyTransaction.id)).where(
        EmoneyTransaction.created_at >= start,
        EmoneyTransaction.created_at < end,
        EmoneyTransaction.settlement_batch_id.is_(None),
        EmoneyTransaction.status == "SUCCESS",
    )
    unsettled_result = await db.execute(unsettled_stmt)

    avg_deduct = total_deducted / total_emoney if total_emoney > 0 else 0

    return EmoneyReport(
        total_emoney_transactions=total_emoney,
        total_deducted=total_deducted,
        success_count=success_count,
        failed_count=failed_count,
        lost_contact_count=lost_contact_count,
        average_deduct_amount=round(avg_deduct, 2),
        unsettled_count=unsettled_result.scalar() or 0,
        settled_count=settled_result.scalar() or 0,
    )


@router.get("/shift", response_model=ShiftReport)
async def get_shift_report(
    date_from: date = Query(...),
    date_to: date = Query(...),
    shift_id: int | None = Query(None),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> ShiftReport:
    """Get parking shift report for date range (both dates inclusive)."""
    tz_name = get_settings().app_timezone
    # Money is taken at exit: a car in at 23:00 and paid at 01:00 belongs to
    # the payment day. Unpaid (ACTIVE) rows have no exit_time yet.
    local_day = func.date(
        func.timezone(
            tz_name, func.coalesce(ParkingTransaction.exit_time, ParkingTransaction.entry_time)
        )
    )

    query = select(
        Shift.id.label("shift_id"),
        Shift.name.label("shift_name"),
        local_day.label("date"),
        ParkingTransaction.operator_id,
        User.full_name.label("operator_name"),
        func.count(ParkingTransaction.id).label("total_transactions"),
        func.sum(ParkingTransaction.fee).label("total_revenue"),
        func.sum(
            case((ParkingTransaction.payment_method == "CASH", ParkingTransaction.fee), else_=0)
        ).label("cash_revenue"),
        func.sum(
            case((ParkingTransaction.payment_method == "EMONEY", ParkingTransaction.fee), else_=0)
        ).label("emoney_revenue"),
        func.sum(
            case((ParkingTransaction.payment_method == "RFID_MEMBER", ParkingTransaction.fee), else_=0)
        ).label("rfid_revenue"),
        func.sum(
            case((ParkingTransaction.status == "ACTIVE", 1), else_=0)
        ).label("active_transactions"),
        func.sum(
            case((ParkingTransaction.status == "COMPLETED", 1), else_=0)
        ).label("completed_transactions"),
    ).select_from(ParkingTransaction).outerjoin(
        # Outer join: sites without a shift master still get their takings.
        Shift, ParkingTransaction.shift_id == Shift.id
    ).outerjoin(
        User, User.id == ParkingTransaction.operator_id
    ).where(
        # Compare local calendar dates on both bounds so the selected end day
        # is fully included (the summary endpoints use the same inclusive rule).
        local_day >= date_from,
        local_day <= date_to,
    ).group_by(
        Shift.id, Shift.name, local_day,
        ParkingTransaction.operator_id, User.full_name,
    )

    if shift_id:
        query = query.where(Shift.id == shift_id)

    result = await db.execute(query)
    rows = result.all()

    items = []
    total_revenue = 0
    total_transactions = 0

    for row in rows:
        item = ShiftReportItem(
            shift_id=row.shift_id,
            shift_name=row.shift_name or "Tanpa shift",
            date=row.date,
            operator_id=row.operator_id,
            operator_name=row.operator_name,
            total_transactions=row.total_transactions or 0,
            total_revenue=row.total_revenue or 0,
            cash_revenue=row.cash_revenue or 0,
            emoney_revenue=row.emoney_revenue or 0,
            rfid_revenue=row.rfid_revenue or 0,
            active_transactions=row.active_transactions or 0,
            completed_transactions=row.completed_transactions or 0,
            average_fee=round(
                (row.total_revenue or 0) / max(row.total_transactions or 1, 1), 2
            ),
        )
        items.append(item)
        total_revenue += item.total_revenue
        total_transactions += item.total_transactions

    return ShiftReport(
        items=items,
        total_revenue=total_revenue,
        total_transactions=total_transactions,
    )


@router.get("/exit-gate")
async def get_exit_gate_report(
    date_from: date = Query(...),
    date_to: date = Query(...),
    gate_out_id: int | None = Query(None),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> dict:
    """Paid tickets per exit booth (Compass "Laporan Penerimaan Uang Parkir").

    One row per completed transaction, by local payment (exit) day, with totals
    per payment method.
    """
    start, end = _local_bounds(date_from, date_to)
    query = (
        select(
            ParkingTransaction,
            Gate.name.label("gate_name"),
            func.coalesce(User.full_name, User.username).label("operator_name"),
            VehicleType.name.label("vehicle_type"),
            LostTicketReport.penalty_amount,
        )
        .outerjoin(Gate, Gate.id == ParkingTransaction.gate_out_id)
        .outerjoin(LostTicketReport, LostTicketReport.transaction_id == ParkingTransaction.id)
        .outerjoin(User, User.id == ParkingTransaction.operator_id)
        .outerjoin(VehicleType, VehicleType.id == ParkingTransaction.vehicle_type_id)
        .where(
            ParkingTransaction.status == "COMPLETED",
            ParkingTransaction.exit_time >= start,
            ParkingTransaction.exit_time < end,
        )
        .order_by(ParkingTransaction.exit_time, ParkingTransaction.id)
    )
    if gate_out_id is not None:
        query = query.where(ParkingTransaction.gate_out_id == gate_out_id)

    items: list[dict] = []
    by_method: dict[str, int] = {}
    total_penalty = 0
    for tx, gate_name, operator_name, vehicle_type, penalty in (await db.execute(query)).all():
        fee = tx.fee or 0
        total_penalty += penalty or 0
        method = tx.payment_method or "LAINNYA"
        by_method[method] = by_method.get(method, 0) + fee
        items.append({
            "no": len(items) + 1,
            "barcode": tx.barcode,
            "plate_number": tx.plate_number,
            "exit_time": tx.exit_time,
            "gate_name": gate_name,
            "operator_name": operator_name,
            "vehicle_type": vehicle_type,
            "payment_method": method,
            "fee": fee,
            "penalty": penalty or 0,
        })
    total = sum(by_method.values())
    return {
        "items": items,
        "total_count": len(items),
        "total_amount": total,
        "total_penalty": total_penalty,
        "total_tariff": total - total_penalty,
        "by_method": by_method,
    }


@router.get("/lost-tickets")
async def get_lost_ticket_report(
    date_from: date = Query(...),
    date_to: date = Query(...),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> dict:
    """Lost-ticket records with the driver's identity, by local report day."""
    start, end = _local_bounds(date_from, date_to)
    rows = await db.execute(
        select(
            LostTicketReport,
            ParkingTransaction.entry_time,
            ParkingTransaction.exit_time,
            ParkingTransaction.status,
            Gate.name.label("gate_name"),
            func.coalesce(User.full_name, User.username).label("operator_name"),
        )
        .join(ParkingTransaction, ParkingTransaction.id == LostTicketReport.transaction_id)
        .outerjoin(Gate, Gate.id == LostTicketReport.gate_out_id)
        .outerjoin(User, User.id == LostTicketReport.operator_id)
        .where(LostTicketReport.created_at >= start, LostTicketReport.created_at < end)
        .order_by(LostTicketReport.created_at)
    )
    items = []
    for report, entry_time, exit_time, status, gate_name, operator_name in rows.all():
        items.append({
            "resi": report.resi,
            "plate_number": report.plate_number,
            "driver_name": report.driver_name,
            "id_number": report.id_number,
            "address": ", ".join(
                p for p in (
                    report.address,
                    f"RT/RW {report.rt_rw}" if report.rt_rw else None,
                    report.kelurahan, report.kecamatan, report.city,
                ) if p
            ),
            "notes": report.notes,
            "entry_time": entry_time,
            "exit_time": exit_time,
            "paid": status == "COMPLETED",
            "tariff": report.tariff_amount or 0,
            "penalty": report.penalty_amount or 0,
            "gate_name": gate_name,
            "operator_name": operator_name,
        })
    return {
        "items": items,
        "total_count": len(items),
        "total_penalty": sum(i["penalty"] for i in items),
    }


@router.get("/summary/daily", response_model=SummaryReport)
async def get_daily_report(
    report_date: date = Query(..., alias="date"),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> SummaryReport:
    """Get summary report for a single day."""
    return await get_summary_report(
        date_from=report_date,
        date_to=report_date,
        db=db,
        current_user=current_user,
    )


@router.get("/summary/weekly", response_model=SummaryReport)
async def get_weekly_report(
    year: int = Query(...),
    week: int = Query(..., ge=1, le=53),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> SummaryReport:
    """Get summary report for an ISO week (Monday-Sunday)."""
    try:
        monday = date.fromisocalendar(year, week, 1)
    except ValueError as e:
        raise HTTPException(status_code=400, detail="Year has no ISO week 53") from e

    return await get_summary_report(
        date_from=monday,
        date_to=monday + timedelta(days=6),
        db=db,
        current_user=current_user,
    )


@router.get("/summary/monthly", response_model=SummaryReport)
async def get_monthly_report(
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> SummaryReport:
    """Get summary report for a specific month."""
    from calendar import monthrange

    start = date(year, month, 1)
    end = date(year, month, monthrange(year, month)[1])

    return await get_summary_report(
        date_from=start,
        date_to=end,
        db=db,
        current_user=current_user,
    )


@router.get("/summary/export")
async def export_summary(
    format: str = Query(..., pattern="^(csv|xlsx|pdf)$"),
    date_from: date = Query(...),
    date_to: date = Query(...),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
):
    """Export summary report in specified format."""
    report = await get_summary_report(
        date_from=date_from,
        date_to=date_to,
        db=db,
        current_user=current_user,
    )

    site_result = await db.execute(select(SiteConfig))
    site = site_result.scalar_one_or_none()
    site_name = site.name if site else "E-Parking"

    if format == "csv":
        content = export_summary_csv(report, date_from, date_to)
        media_type = "text/csv"
        ext = "csv"
    elif format == "xlsx":
        content = export_summary_xlsx(report, site_name, date_from, date_to)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ext = "xlsx"
    else:  # pdf
        content = export_summary_pdf(report, site_name, date_from, date_to)
        media_type = "application/pdf"
        ext = "pdf"

    filename = f"Ringkasan_Laporan_{date_from}_{date_to}.{ext}"

    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _site_name(db: AsyncSession) -> str:
    site = (await db.execute(select(SiteConfig))).scalar_one_or_none()
    return site.name if site else "E-Parking"


def _xlsx(content: bytes, filename: str) -> Response:
    return Response(
        content=content,
        media_type=XLSX,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/revenue/daily")
async def get_revenue_daily(
    month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    gate_out_id: int | None = Query(None),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> dict:
    """Units and takings per day x shift x vehicle type for each exit booth."""
    year, mon = (int(p) for p in month.split("-"))
    if not 1 <= mon <= 12:
        raise HTTPException(status_code=422, detail="Bulan tidak valid")
    return await revenue_report.daily_report(db, year, mon, gate_out_id)


@router.get("/revenue/daily/export")
async def export_revenue_daily(
    month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    gate_out_id: int | None = Query(None),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> Response:
    report = await get_revenue_daily(month, gate_out_id, db, current_user)
    content = revenue_report.daily_xlsx(report, await _site_name(db))
    return _xlsx(content, f"Pendapatan_Harian_{month}.xlsx")


@router.get("/revenue/yearly")
async def get_revenue_yearly(
    year: int = Query(..., ge=2000, le=2100),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> dict:
    """Months x exit booths with parking tax and visits per vehicle type."""
    return await revenue_report.yearly_report(db, year)


@router.get("/revenue/yearly/export")
async def export_revenue_yearly(
    year: int = Query(..., ge=2000, le=2100),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> Response:
    report = await revenue_report.yearly_report(db, year)
    content = revenue_report.yearly_xlsx(report, await _site_name(db))
    return _xlsx(content, f"Pendapatan_Tahunan_{year}.xlsx")


@router.get("/access-log")
async def get_access_log(
    date_from: date = Query(...),
    date_to: date = Query(...),
    gate_id: int | None = Query(None),
    kind: str = Query("all", pattern="^(all|guest|member)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> dict:
    """Every pass through a gate (Compass Log Akses Pintu / Log Tamu / Log Member / Foto)."""
    start, end = _local_bounds(date_from, date_to)
    return await access_report.access_log(
        db, start, end, gate_id=gate_id, kind=kind, skip=skip, limit=limit
    )


@router.get("/access-log/export")
async def export_access_log(
    date_from: date = Query(...),
    date_to: date = Query(...),
    gate_id: int | None = Query(None),
    kind: str = Query("all", pattern="^(all|guest|member)$"),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> Response:
    start, end = _local_bounds(date_from, date_to)
    # ponytail: capped at 20k rows; split the period if a site ever needs more.
    report = await access_report.access_log(
        db, start, end, gate_id=gate_id, kind=kind, limit=20000
    )
    label = {"all": "Semua", "guest": "Umum", "member": "Member"}[kind]
    title = f"Log akses {label} — Periode {date_from:%d/%m/%Y} s/d {date_to:%d/%m/%Y}"
    report["site_name"] = await _site_name(db)
    return _xlsx(access_report.access_log_xlsx(report, title), f"Log_Akses_{label}_{date_from}_{date_to}.xlsx")


@router.get("/gate-activity")
async def get_gate_activity(
    date_from: date = Query(...),
    date_to: date = Query(...),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> dict:
    """Vehicles per gate, guest vs member (Compass Laporan Aktivitas Akses Pintu)."""
    start, end = _local_bounds(date_from, date_to)
    return await access_report.gate_activity(db, start, end)
