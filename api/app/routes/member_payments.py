"""Paid membership: fee payments that extend a member's validity, with receipts.

Member fees are their own revenue stream; reports show them beside parking,
never inside parking revenue or the parking tax.

Void (admin, for mistakes) keeps the row for the audit trail and drops it from
revenue. Validity is rolled back only when it is safe: the voided payment is
the member's latest non-void one and valid_until still equals its period_to
(nobody edited it since). Then valid_until goes back to the day before the
voided period started. Otherwise valid_until is left alone and the response
says to correct it by hand.
"""

import calendar
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.middleware.auth import require_admin, require_operator
from api.app.models.member import Member
from api.app.models.member_payment import MemberPayment
from api.app.models.site_config import SiteConfig
from api.app.models.user import User
from api.app.models.vehicle_type import VehicleType
from api.app.services.audit import log_action
from api.app.services.report_export import export_member_payments_xlsx
from api.database import get_db
from shared.config import get_settings

router = APIRouter(tags=["Member Payments"])

# Serialises receipt numbering across members (the member row lock only covers one member).
_RECEIPT_LOCK = 0x4D425250  # "MBRP"


class MemberPaymentCreate(BaseModel):
    months: int = Field(..., ge=1, le=24)
    amount: int | None = Field(None, ge=0)
    notes: str | None = Field(None, max_length=500)


class MemberPaymentVoid(BaseModel):
    reason: str = Field(..., min_length=1, max_length=500)


def _tz() -> ZoneInfo:
    return ZoneInfo(get_settings().app_timezone)


def add_months(start: date, months: int) -> date:
    """Same day-of-month ``months`` later; a missing day (31 Feb) rolls to the 1st after."""
    y, m = divmod(start.month - 1 + months, 12)
    y, m = start.year + y, m + 1
    last = calendar.monthrange(y, m)[1]
    return date(y, m, start.day) if start.day <= last else date(y, m, last) + timedelta(days=1)


def membership_period(today: date, valid_until: date | None, months: int) -> tuple[date, date]:
    """Still valid -> continue the day after valid_until; expired/new -> start today.

    The period ends the day before the same date ``months`` later
    (1 Jan + 1 -> 31 Jan, 31 Jan + 1 -> 28/29 Feb).
    """
    start = max(today, valid_until + timedelta(days=1)) if valid_until else today
    return start, add_months(start, months) - timedelta(days=1)


async def _next_receipt_no(db: AsyncSession, now: datetime) -> str:
    await db.execute(select(func.pg_advisory_xact_lock(_RECEIPT_LOCK)))
    prefix = f"MBR-{now:%y%m%d}-"
    last = await db.scalar(
        select(func.max(MemberPayment.receipt_no)).where(
            MemberPayment.receipt_no.like(f"{prefix}%")
        )
    )
    return f"{prefix}{int(last[-4:]) + 1 if last else 1:04d}"


async def _receipts(db: AsyncSession, payments: list[MemberPayment]) -> list[dict]:
    """Receipt/report rows with the site header (operator names batched)."""
    site = (await db.execute(select(SiteConfig))).scalars().first()
    user_ids = {p.operator_id for p in payments if p.operator_id}
    names = {
        uid: full or uname
        for uid, full, uname in (await db.execute(
            select(User.id, User.full_name, User.username).where(User.id.in_(user_ids))
        )).all()
    } if user_ids else {}
    tz = _tz()
    out = []
    for p in payments:
        out.append({
            "id": p.id,
            "receipt_no": p.receipt_no,
            "paid_at": p.created_at.astimezone(tz).isoformat(),
            "site_name": site.name if site else "E-Parking",
            "site_address": " ".join(filter(None, [site.address, site.city])) if site else None,
            "site_phone": site.phone if site else None,
            "member_id": p.member_id,
            "member_name": p.member_name,
            "card_number": p.card_number,
            "plate_number": p.plate_number,
            "vehicle_type": p.vehicle_type_name,
            "months": p.months,
            "period_from": p.period_from.isoformat(),
            "period_to": p.period_to.isoformat(),
            "amount": p.amount,
            "payment_method": p.payment_method,
            "operator_name": names.get(p.operator_id) if p.operator_id else None,
            "notes": p.notes,
            "is_void": p.is_void,
            "void_reason": p.void_reason,
        })
    return out


def _audit_ctx(request: Request, user: dict) -> dict:
    return {
        "user_id": int(user["sub"]) if user.get("sub") else None,
        "username": user.get("username"),
        "ip_address": request.client.host if request.client else None,
        "user_agent": request.headers.get("user-agent"),
    }


@router.post("/members/{member_id}/payments")
async def create_member_payment(
    member_id: int,
    data: MemberPaymentCreate,
    request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
    user: dict = Depends(require_operator),
) -> dict:
    """Take a membership fee, extend the member and return the receipt."""
    # Row lock: a double-clicked submit waits here and then extends from the
    # first payment's new valid_until instead of both extending the same period.
    member = await db.scalar(select(Member).where(Member.id == member_id).with_for_update())
    if member is None:
        raise HTTPException(status_code=404, detail="Member not found")
    fee = 0
    if member.vehicle_type_id:
        fee = await db.scalar(
            select(VehicleType.member_monthly_fee).where(VehicleType.id == member.vehicle_type_id)
        ) or 0
    default_amount = fee * data.months
    # Operators charge the configured fee only; admins may override (incl. 0 = gratis).
    if user.get("role") != "admin":
        if not fee:
            raise HTTPException(
                status_code=422,
                detail="Iuran belum diatur — minta admin mengatur di Pengaturan → Jenis Kendaraan",
            )
        if data.amount is not None and data.amount != default_amount:
            raise HTTPException(status_code=403, detail="Hanya admin yang boleh mengubah jumlah bayar")
        amount = default_amount
    elif data.amount is not None:
        amount = data.amount
    elif fee:
        amount = default_amount
    else:
        raise HTTPException(
            status_code=422,
            detail="Iuran member untuk jenis kendaraan ini belum diatur; isi jumlah bayar",
        )

    now = datetime.now(_tz())
    period_from, period_to = membership_period(now.date(), member.valid_until, data.months)
    operator_id = int(user["sub"]) if user.get("sub") else None
    payment = MemberPayment(
        member_id=member.id,
        member_name=member.name,
        card_number=member.card_number,
        plate_number=member.plate_number,
        vehicle_type_name=member.vehicle_type.name if member.vehicle_type else None,
        receipt_no=await _next_receipt_no(db, now),
        months=data.months,
        amount=amount,
        payment_method="CASH",
        period_from=period_from,
        period_to=period_to,
        operator_id=operator_id if operator_id and await db.get(User, operator_id) else None,
        notes=data.notes,
    )
    db.add(payment)
    if member.valid_from is None:
        member.valid_from = period_from
    member.valid_until = period_to
    member.is_active = True
    await db.flush()
    await db.refresh(payment)
    await log_action(
        db,
        action="MEMBER_PAYMENT",
        entity_type="MemberPayment",
        entity_id=str(payment.id),
        details={
            "receipt_no": payment.receipt_no,
            "member_id": member.id,
            "months": data.months,
            "amount": amount,
            "default_amount": default_amount,
            "period_from": period_from.isoformat(),
            "period_to": period_to.isoformat(),
        },
        **_audit_ctx(request, user),
    )
    await db.commit()
    return (await _receipts(db, [payment]))[0]


@router.get("/members/{member_id}/payments")
async def list_member_payments(
    member_id: int,
    db: AsyncSession = Depends(get_db, scope="function"),
    user: dict = Depends(require_operator),
) -> list[dict]:
    """Payment history of one member, newest first (void rows included)."""
    payments = list((await db.execute(
        select(MemberPayment)
        .where(MemberPayment.member_id == member_id)
        .order_by(MemberPayment.id.desc())
    )).scalars())
    return await _receipts(db, payments)


async def _in_range(db: AsyncSession, date_from: date, date_to: date) -> list[dict]:
    if date_to < date_from:
        raise HTTPException(status_code=400, detail="date_to before date_from")
    day = func.date(func.timezone(get_settings().app_timezone, MemberPayment.created_at))
    payments = list((await db.execute(
        select(MemberPayment)
        .where(day >= date_from, day <= date_to)
        .order_by(MemberPayment.id)
    )).scalars())
    return await _receipts(db, payments)


@router.get("/member-payments")
async def list_payments(
    date_from: date = Query(...),
    date_to: date = Query(...),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: dict = Depends(require_admin),
) -> dict:
    """Payments in a local-date range; void rows listed but not counted."""
    items = await _in_range(db, date_from, date_to)
    valid = [i for i in items if not i["is_void"]]
    return {"items": items, "total_count": len(valid), "total_amount": sum(i["amount"] for i in valid)}


@router.get("/member-payments/export")
async def export_payments(
    date_from: date = Query(...),
    date_to: date = Query(...),
    db: AsyncSession = Depends(get_db, scope="function"),
    user: dict = Depends(require_admin),
) -> Response:
    items = await _in_range(db, date_from, date_to)
    site = (await db.execute(select(SiteConfig))).scalars().first()
    content = export_member_payments_xlsx(items, site.name if site else "E-Parking", date_from, date_to)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition":
                f'attachment; filename="Pembayaran_Member_{date_from}_{date_to}.xlsx"'
        },
    )


@router.post("/member-payments/{payment_id}/void")
async def void_payment(
    payment_id: int,
    data: MemberPaymentVoid,
    request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
    user: dict = Depends(require_admin),
) -> dict:
    """Cancel a mistaken payment (see module docstring for the validity rule)."""
    payment = await db.get(MemberPayment, payment_id)
    if payment is None:
        raise HTTPException(status_code=404, detail="Pembayaran tidak ditemukan")
    member = None
    if payment.member_id:
        member = await db.scalar(
            select(Member).where(Member.id == payment.member_id).with_for_update()
        )
    await db.refresh(payment, with_for_update=True)
    if payment.is_void:
        raise HTTPException(status_code=409, detail="Pembayaran sudah dibatalkan")

    latest_id = await db.scalar(
        select(func.max(MemberPayment.id)).where(
            MemberPayment.member_id == payment.member_id, MemberPayment.is_void.is_(False)
        )
    ) if member else None
    adjusted = bool(member and latest_id == payment.id and member.valid_until == payment.period_to)
    if adjusted:
        member.valid_until = payment.period_from - timedelta(days=1)

    payment.is_void = True
    payment.void_reason = data.reason
    await db.flush()
    await log_action(
        db,
        action="MEMBER_PAYMENT_VOID",
        entity_type="MemberPayment",
        entity_id=str(payment.id),
        details={
            "receipt_no": payment.receipt_no,
            "amount": payment.amount,
            "reason": data.reason,
            "validity_adjusted": adjusted,
            "member_valid_until": member.valid_until.isoformat()
            if member and member.valid_until else None,
        },
        **_audit_ctx(request, user),
    )
    await db.commit()
    return {
        **(await _receipts(db, [payment]))[0],
        "validity_adjusted": adjusted,
        "member_valid_until": member.valid_until.isoformat()
        if member and member.valid_until else None,
        "message": "Masa berlaku member dikembalikan"
        if adjusted
        else "Masa berlaku member tidak diubah; koreksi manual bila perlu",
    }
