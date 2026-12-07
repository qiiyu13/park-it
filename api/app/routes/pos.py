"""POS (booth) management routes."""

import json
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.middleware.api_key import (
    Booth,
    ensure_booth_code,
    new_booth_key,
    require_api_key,
)
from api.app.middleware.auth import require_admin, require_auth, require_operator
from api.app.models.gate import Gate
from api.app.models.parking_transaction import ParkingTransaction
from api.app.models.pos import Pos
from api.app.schemas.common import SuccessResponse
from api.app.schemas.pos import (
    BoothHeartbeat,
    BoothHeartbeatResponse,
    BoothRegisterRequest,
    PendingOpenRequest,
    PosCreate,
    PosResponse,
    PosUpdate,
    ReprintReceiptRequest,
)
from api.app.services.shift_utils import get_current_shift
from api.database import get_db
from shared.config import get_settings
from shared.logging import get_logger
from shared.redis import redis_client

logger = get_logger("pos_routes")
router = APIRouter(prefix="/pos", tags=["POS / Booth"])


def _is_local_address(ip: str | None) -> bool:
    """True when this machine owns the address (binding to it succeeds)."""
    import socket

    if not ip:
        return False
    try:
        with socket.socket(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind((ip, 0))
        return True
    except OSError:
        return False


@router.get("/by-ip", response_model=PosResponse)
async def get_pos_by_ip(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
) -> PosResponse:
    """Get POS booth by client IP address.

    Used by POS frontend to auto-detect which booth this PC belongs to.
    Falls back to X-Forwarded-For if behind a proxy.
    """
    # Get client IP (handle proxy)
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        client_ip = forwarded.split(",")[0].strip()
    else:
        client_ip = request.client.host if request.client else None

    if not client_ip:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Could not determine client IP")

    # Try exact match first
    result = await db.execute(select(Pos).where(Pos.ip_address == client_ip))
    pos = result.scalar_one_or_none()

    # Fallback: try matching without port or handle localhost
    if pos is None and client_ip in ("127.0.0.1", "::1", "localhost"):
        # Browser on the server PC itself (server + booth combo): pick the booth
        # whose IP belongs to this machine, not just any active booth — with a
        # second booth on the LAN the server's POS opened as the wrong lane.
        active = (
            (await db.execute(select(Pos).where(Pos.is_active.is_(True)).order_by(Pos.id)))
            .scalars()
            .all()
        )
        pos = next((p for p in active if _is_local_address(p.ip_address)), None)
        if pos is None and active:
            pos = active[0]

    # Single-booth fallback: a cashier PC can have several NIC addresses (or a
    # DHCP lease change), so an exact IP match is not always possible. With
    # exactly one active booth there is no ambiguity about which lane owns it.
    if pos is None:
        active = (
            (await db.execute(select(Pos).where(Pos.is_active.is_(True))))
            .scalars()
            .all()
        )
        if len(active) == 1:
            pos = active[0]
            logger.warning(
                "pos_detected_single_booth_fallback",
                pos_id=pos.id,
                code=pos.code,
                ip=client_ip,
            )

    if pos is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No POS booth configured for IP {client_ip}",
        )

    logger.info("pos_detected_by_ip", pos_id=pos.id, code=pos.code, ip=client_ip)
    return PosResponse.model_validate(pos)


@router.get("/shift-summary")
async def get_shift_summary(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_auth),
) -> dict:
    """Return current shift name, time range, and aggregated POS totals for today.

    Used by POS frontend status bar. Falls back to empty payload if no active shift.
    """
    # Shift totals are an operational-day concept: build tz-aware bounds in
    # the facility timezone. Comparing a naive local midnight to a timestamptz
    # column shifted the window by the UTC offset (7h in Jakarta).
    tz = ZoneInfo(get_settings().app_timezone)
    now = datetime.now(tz)
    today_start = datetime.combine(now.date(), time.min, tzinfo=tz)
    tomorrow_start = today_start + timedelta(days=1)

    # Resolve current shift by wall-clock time (handles overnight wrap)
    active_shift = await get_current_shift(db)

    # Aggregate today's completed cash transactions for current operator
    operator_id = current_user.get("sub")
    try:
        operator_id_int = int(operator_id) if operator_id is not None else None
    except (TypeError, ValueError):
        operator_id_int = None

    # fee, not paid_amount: paid_amount is the cash handed over, change included.
    cash_q = select(
        func.coalesce(func.sum(ParkingTransaction.fee), 0),
        func.count(ParkingTransaction.id),
    ).where(
        ParkingTransaction.exit_time >= today_start,
        ParkingTransaction.exit_time < tomorrow_start,
        ParkingTransaction.payment_method == "CASH",
    )
    if operator_id_int is not None:
        cash_q = cash_q.where(ParkingTransaction.operator_id == operator_id_int)

    cash_collected, transaction_count = (await db.execute(cash_q)).one()

    if active_shift:
        time_range = f"{active_shift.start_time.strftime('%H:%M')} - {active_shift.end_time.strftime('%H:%M')}"
        shift_name = active_shift.name
    else:
        shift_name = ""
        time_range = ""

    return {
        "shift_name": shift_name,
        "shift_time_range": time_range,
        "cash_collected": int(cash_collected or 0),
        "transaction_count": int(transaction_count or 0),
    }


@router.post("/heartbeat", response_model=BoothHeartbeatResponse)
async def booth_heartbeat(
    payload: BoothHeartbeat,
    db: AsyncSession = Depends(get_db),
    booth: Booth = Depends(require_api_key),
) -> BoothHeartbeatResponse:
    """Booth liveness check.

    Authenticated by ``X-API-Key`` (the same INTERNAL_API_KEY the booth
    received via the enrollment flow). booth_bridge POSTs every 15s; we
    record ``last_seen_at`` and the self-reported status snapshot so admin
    UI + parking-doctor can show which booths are alive without an operator
    phone call.

    A heartbeat for an unknown booth_code is rejected with 404 rather than
    silently auto-creating a Pos row — the wizard owns booth registration.
    """
    ensure_booth_code(booth, payload.booth_code)
    result = await db.execute(select(Pos).where(Pos.code == payload.booth_code))
    pos = result.scalar_one_or_none()
    if pos is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown booth_code {payload.booth_code} — register it in the wizard first.",
        )

    now = datetime.now(UTC)
    pos.last_seen_at = now
    pos.last_status = {
        "rfid_connected": payload.rfid_connected,
        "gate_connected": payload.gate_connected,
        "ws_clients": payload.ws_clients,
        "last_card_at": payload.last_card_at,
        "bridge_version": payload.bridge_version,
        "gate_mismatch": payload.gate_mismatch,
    }
    await db.commit()
    return BoothHeartbeatResponse(booth_code=pos.code, last_seen_at=now)


@router.post("/register", response_model=PosResponse, status_code=status.HTTP_201_CREATED)
async def register_booth(
    payload: BoothRegisterRequest,
    db: AsyncSession = Depends(get_db),
    booth: Booth = Depends(require_api_key),
) -> PosResponse:
    """Enrolled booth self-registration (machine-to-machine).

    Replaces the manual "add POS row" step in the admin UI. A booth that
    completed enrollment already holds the server-wide API key, so creating
    its own row is no additional privilege. Idempotent by booth_code.
    """
    ensure_booth_code(booth, payload.booth_code)
    gate = None
    if payload.default_gate_code:
        gate = (
            await db.execute(
                select(Gate).where(Gate.code == payload.default_gate_code)
            )
        ).scalar_one_or_none()
    if booth is not None and gate is not None and gate.pos_id not in (None, booth["pos_id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Gate belongs to another booth"
        )

    result = await db.execute(select(Pos).where(Pos.code == payload.booth_code))
    pos = result.scalar_one_or_none()
    if pos is None:
        pos = Pos(
            name=payload.name,
            code=payload.booth_code,
            ip_address=payload.ip_address,
            default_gate_id=gate.id if gate else None,
            booth_peripherals={},
            is_active=True,
        )
        db.add(pos)
    else:
        pos.name = payload.name
        if payload.ip_address:
            pos.ip_address = payload.ip_address
        if gate is not None:
            pos.default_gate_id = gate.id
        pos.is_active = True

    await db.commit()
    await db.refresh(pos)
    logger.info(
        "booth_registered",
        pos_id=pos.id,
        code=pos.code,
        gate=payload.default_gate_code,
        gate_found=gate is not None,
    )
    return PosResponse.model_validate(pos)


@router.get("", response_model=list[PosResponse])
async def list_pos(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_admin),
) -> list[PosResponse]:
    """List all POS booths."""
    result = await db.execute(select(Pos))
    pos_list = result.scalars().all()
    return [PosResponse.model_validate(p) for p in pos_list]


@router.post("", response_model=PosResponse, status_code=status.HTTP_201_CREATED)
async def create_pos(
    data: PosCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_admin),
) -> PosResponse:
    """Create a new POS booth."""
    pos = Pos(**data.model_dump())
    db.add(pos)
    await db.commit()
    await db.refresh(pos)
    logger.info("pos_created", pos_id=pos.id, code=pos.code)
    return PosResponse.model_validate(pos)


@router.post("/{pos_id}/rotate-key")
async def rotate_pos_key(
    pos_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_admin),
) -> dict:
    """Issue a new booth API key (shown once); the old key stops working now."""
    pos = await db.get(Pos, pos_id)
    if pos is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="POS not found")
    key = new_booth_key(pos)
    await db.commit()
    logger.info("pos_key_rotated", pos_id=pos.id, code=pos.code, by=current_user.get("sub"))
    return {"pos_id": pos.id, "code": pos.code, "api_key": key}


@router.get("/{pos_id}", response_model=PosResponse)
async def get_pos(
    pos_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_admin),
) -> PosResponse:
    """Get POS by ID."""
    pos = await db.get(Pos, pos_id)
    if pos is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="POS not found")
    return PosResponse.model_validate(pos)


@router.patch("/{pos_id}", response_model=PosResponse)
async def update_pos(
    pos_id: int,
    data: PosUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_admin),
) -> PosResponse:
    """Update POS configuration."""
    pos = await db.get(Pos, pos_id)
    if pos is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="POS not found")

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(pos, field, value)

    await db.commit()
    await db.refresh(pos)
    logger.info("pos_updated", pos_id=pos.id)
    return PosResponse.model_validate(pos)


@router.delete("/{pos_id}", response_model=SuccessResponse)
async def delete_pos(
    pos_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_admin),
) -> SuccessResponse:
    """Delete POS booth."""
    pos = await db.get(Pos, pos_id)
    if pos is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="POS not found")
    await db.delete(pos)
    await db.commit()
    logger.info("pos_deleted", pos_id=pos_id)
    return SuccessResponse(message="POS deleted")


@router.post("/reprint-receipt")
async def reprint_last_receipt(
    payload: ReprintReceiptRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(require_operator),
) -> dict:
    """Print the receipt for the last completed transaction at this gate (F12)."""
    gate = await db.get(Gate, payload.gate_id)
    if gate is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gate not found")

    tx = (
        await db.execute(
            select(ParkingTransaction)
            .where(
                ParkingTransaction.gate_out_id == gate.id,
                ParkingTransaction.status == "COMPLETED",
            )
            .order_by(
                ParkingTransaction.exit_time.desc().nullslast(),
                ParkingTransaction.id.desc(),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if tx is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Belum ada transaksi selesai di gate ini",
        )

    from api.app.services.payment import _enqueue_print_receipt

    await _enqueue_print_receipt(
        db,
        gate.code,
        {
            "transaction_id": tx.id,
            "barcode": tx.barcode,
            "plate_number": tx.plate_number,
            "entry_time": tx.entry_time.isoformat() if tx.entry_time else None,
            "exit_time": tx.exit_time.isoformat() if tx.exit_time else None,
            "fee": tx.fee or 0,
            "paid_amount": tx.paid_amount or 0,
            "payment_method": tx.payment_method,
        },
        # Reprints are operator-triggered: they must ignore the auto-print
        # setting and must not be swallowed by ARQ's per-transaction job id.
        unique=True,
        force=True,
    )
    logger.info("receipt_reprint_queued", gate_id=gate.code, transaction_id=tx.id)
    return {"success": True, "transaction_id": tx.id}


@router.post("/pending-print")
async def take_pending_print(
    payload: PendingOpenRequest,
    booth: Booth = Depends(require_api_key),
) -> dict:
    """Booth bridge poller: take queued print jobs for printers on this booth PC.

    Each job is {data_b64, device, baudrate, queued_at}; a blank device means
    the booth's own receipt_printer from booth.json. Jobs older than
    BOOTH_PRINT_MAX_AGE_S are dropped here (server clock on both ends, so a
    drifting booth PC clock can't eat receipts): after a bridge outage the
    backlog belongs to cars that already left.
    """
    import time

    from workers.critical.print_worker import BOOTH_PRINT_MAX_AGE_S, booth_print_key

    ensure_booth_code(booth, payload.booth_code)

    await redis_client.connect()
    raw_jobs = await redis_client.client.lpop(booth_print_key(payload.booth_code), 10) or []
    jobs = []
    now = time.time()
    for raw in raw_jobs:
        try:
            job = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("booth_print_job_invalid", booth=payload.booth_code)
            continue
        queued_at = job.pop("queued_at", None)
        if queued_at is not None and now - float(queued_at) > BOOTH_PRINT_MAX_AGE_S:
            logger.warning(
                "booth_print_job_stale_dropped",
                booth=payload.booth_code,
                age_s=round(now - float(queued_at)),
            )
            continue
        jobs.append(job)
    return {"jobs": jobs}


@router.post("/pending-open")
async def take_pending_open(
    payload: PendingOpenRequest,
    db: AsyncSession = Depends(get_db),
    booth: Booth = Depends(require_api_key),
) -> dict:
    """Booth bridge poller: take a queued open for any OUT gate of this booth.

    Admin can open either lane (Kasir Mobil / Kasir Motor); both share the
    booth's relay, so the poller must look at every OUT gate assigned to the
    booth, not just its default lane. ``gate_codes`` tells the bridge which
    gates it owns, so it accepts opens for all of them (POS default lane may
    differ from booth.json default_gate_code).
    """
    ensure_booth_code(booth, payload.booth_code)
    pos = (
        await db.execute(select(Pos).where(Pos.code == payload.booth_code))
    ).scalar_one_or_none()
    if pos is None:
        return {"command": None}

    gate_codes = (
        await db.execute(
            select(Gate.code)
            .where(
                Gate.pos_id == pos.id,
                Gate.direction == "OUT",
                Gate.protocol == "serial",
            )
            .order_by(Gate.code.asc())
        )
    ).scalars().all()

    await redis_client.connect()
    for code in gate_codes:
        raw = await redis_client.client.getdel(f"gate:pending_open:{code}")
        if not raw:
            continue
        try:
            return {"command": json.loads(raw), "gate_codes": list(gate_codes)}
        except json.JSONDecodeError:
            continue
    return {"command": None, "gate_codes": list(gate_codes)}
