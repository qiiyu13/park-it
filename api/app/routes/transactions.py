"""Transaction list routes (operator/admin)."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from api.app.middleware.auth import require_admin, require_operator
from api.app.models.parking_transaction import ParkingTransaction
from api.app.schemas.transaction import TransactionListItem
from api.app.services.audit import log_action
from api.app.services.transaction import void_transaction
from api.app.utils.pagination import PaginationParams, paginated_list
from api.database import get_db
from shared.config import get_settings
from shared.logging import get_logger

logger = get_logger("transaction_routes")

router = APIRouter(prefix="/transactions", tags=["Transactions"])


class TransactionListResponse(BaseModel):
    """Paginated transaction list — used by the admin grid for accurate totals."""

    items: list[TransactionListItem]
    total: int
    skip: int
    limit: int


@router.get("", response_model=TransactionListResponse)
async def list_transactions(
    pagination: PaginationParams = Depends(),
    status_filter: str | None = Query(None, alias="status"),
    payment_method: str | None = Query(None),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_operator),
) -> TransactionListResponse:
    """List parking transactions with optional filters.

    Returns a real total count so the frontend grid can render accurate
    pagination (page X of Y) instead of guessing from the result length.
    """
    # The response schema dereferences these relations; the model defaults to
    # lazy="noload" (to protect non-list call sites), so eager-load them here
    # in batched SELECTs instead of returning null display columns.
    stmt = (
        select(ParkingTransaction)
        .options(
            selectinload(ParkingTransaction.vehicle_type),
            selectinload(ParkingTransaction.gate_in),
            selectinload(ParkingTransaction.gate_out),
            selectinload(ParkingTransaction.shift),
            selectinload(ParkingTransaction.operator),
        )
        .order_by(ParkingTransaction.entry_time.desc())
    )

    if pagination.q:
        stmt = stmt.where(
            ParkingTransaction.barcode.ilike(f"%{pagination.q}%")
            | ParkingTransaction.card_number.ilike(f"%{pagination.q}%")
            | ParkingTransaction.plate_number.ilike(f"%{pagination.q}%")
        )

    if status_filter:
        stmt = stmt.where(ParkingTransaction.status == status_filter.upper())

    if payment_method:
        stmt = stmt.where(ParkingTransaction.payment_method == payment_method.upper())

    # `entry_time` is timestamptz (stored UTC). The picker sends bare local
    # dates, so build tz-aware bounds in the facility's operational timezone
    # (Asia/Jakarta) rather than letting Postgres cast a bare date at the DB
    # session timezone — otherwise day boundaries land on UTC midnight and
    # edge-of-day rows leak across days.
    tz = ZoneInfo(get_settings().app_timezone)
    if date_from:
        start = datetime.combine(date_from, time.min, tzinfo=tz)
        stmt = stmt.where(ParkingTransaction.entry_time >= start)

    if date_to:
        # Inclusive of the whole `date_to` day: upper bound is the start of the
        # next day in local time, so "s/d 2026-05-30" includes all of May 30.
        end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz)
        stmt = stmt.where(ParkingTransaction.entry_time < end)

    result = await paginated_list(
        db, stmt, skip=pagination.skip, limit=pagination.limit
    )
    return TransactionListResponse(
        items=[TransactionListItem.model_validate(t) for t in result.items],
        total=result.total,
        skip=result.skip,
        limit=result.limit,
    )


@router.get("/{tx_id}", response_model=TransactionListItem)
async def get_transaction(
    tx_id: int,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_operator),
) -> TransactionListItem:
    """Get transaction by ID."""
    result = await db.execute(
        select(ParkingTransaction)
        .options(
            selectinload(ParkingTransaction.vehicle_type),
            selectinload(ParkingTransaction.gate_in),
            selectinload(ParkingTransaction.gate_out),
            selectinload(ParkingTransaction.shift),
            selectinload(ParkingTransaction.operator),
        )
        .where(ParkingTransaction.id == tx_id)
    )
    tx = result.scalar_one_or_none()
    if tx is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return TransactionListItem.model_validate(tx)


class VoidRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=200)


@router.post("/{tx_id}/void")
async def void_ticket(
    tx_id: int,
    data: VoidRequest,
    request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> dict:
    """Admin: close an orphan ACTIVE ticket without payment (audited)."""
    reason = data.reason.strip()
    try:
        tx = await void_transaction(db, tx_id, reason)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    await log_action(
        db,
        action="TRANSACTION_VOID",
        user_id=int(current_user["sub"]) if current_user.get("sub") else None,
        username=current_user.get("username"),
        entity_type="ParkingTransaction",
        entity_id=str(tx.id),
        details={"reason": reason, "barcode": tx.barcode, "plate_number": tx.plate_number},
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return {"success": True, "transaction_id": tx.id, "status": tx.status}


class BulkVoidRequest(BaseModel):
    """Batal every ACTIVE ticket that entered in a time window (e.g. a los-palang hour)."""

    entry_from: datetime
    entry_to: datetime
    gate_in_id: int | None = None
    reason: str = Field(..., min_length=3, max_length=200)
    dry_run: bool = True


BULK_VOID_MAX = 5000


@router.post("/bulk-void")
async def bulk_void_tickets(
    data: BulkVoidRequest,
    request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> dict:
    """Admin/owner: close hanging ACTIVE tickets in an entry-time window (audited per ticket).

    dry_run=true only counts. Same path as the single "Batalkan" button, so
    revenue (COMPLETED only) and area counters stay consistent.
    """
    tz = ZoneInfo(get_settings().app_timezone)
    entry_from, entry_to = (d if d.tzinfo else d.replace(tzinfo=tz) for d in (data.entry_from, data.entry_to))
    if entry_to <= entry_from:
        raise HTTPException(status_code=422, detail="Rentang waktu tidak valid")
    if entry_to > datetime.now(tz) + timedelta(minutes=1):
        raise HTTPException(status_code=422, detail="Batas akhir tidak boleh di masa depan")
    stmt = select(ParkingTransaction.id).where(
        ParkingTransaction.status == "ACTIVE",
        ParkingTransaction.entry_time >= entry_from,
        ParkingTransaction.entry_time < entry_to,
    )
    if data.gate_in_id:
        stmt = stmt.where(ParkingTransaction.gate_in_id == data.gate_in_id)
    ids = (await db.execute(stmt.order_by(ParkingTransaction.id))).scalars().all()
    if len(ids) > BULK_VOID_MAX:
        raise HTTPException(status_code=422, detail=f"Terlalu banyak tiket ({len(ids)}), persempit rentang")
    if data.dry_run:
        return {"success": True, "dry_run": True, "count": len(ids)}

    reason = data.reason.strip()
    user_id = int(current_user["sub"]) if current_user.get("sub") else None
    voided = 0
    for tx_id in ids:
        try:
            tx = await void_transaction(db, tx_id, reason)
        except (LookupError, ValueError):
            continue  # paid or e-money in flight since the count: leave it
        await log_action(
            db,
            action="TRANSACTION_VOID",
            user_id=user_id,
            username=current_user.get("username"),
            entity_type="ParkingTransaction",
            entity_id=str(tx.id),
            details={"reason": reason, "barcode": tx.barcode, "bulk": True},
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
        voided += 1
    await db.commit()
    logger.info("transactions_bulk_voided", count=voided, reason=reason, by=current_user.get("username"))
    return {"success": True, "dry_run": False, "count": len(ids), "voided": voided}
