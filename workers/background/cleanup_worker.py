"""Background cleanup worker jobs."""

import pathlib
import shutil
from datetime import UTC, datetime, timedelta

from shared.logging import get_logger

logger = get_logger("cleanup_worker")

SNAPSHOT_RETENTION_MONTHS = 6
PENDING_PAYMENT_TIMEOUT_MINUTES = 5
# Disk-pressure guard: above HIGH, delete oldest snapshots until below LOW.
SNAPSHOT_DISK_HIGH_PCT = 85
SNAPSHOT_DISK_LOW_PCT = 80


async def _snapshot_retention_months(*, db_factory=None) -> int:
    """Months of snapshots to keep (setting ``snapshot_keep_months``; 0 = forever)."""
    from sqlalchemy import select

    from api.app.models.setting import Setting

    factory = db_factory
    if factory is None:
        from api.database import AsyncSessionLocal

        factory = AsyncSessionLocal

    try:
        async with factory() as db:
            raw = (
                await db.execute(
                    select(Setting.value).where(Setting.key == "snapshot_keep_months")
                )
            ).scalar_one_or_none()
        if raw in (None, ""):
            return SNAPSHOT_RETENTION_MONTHS
        return max(0, int(str(raw).strip()))
    except (ValueError, TypeError):
        logger.warning("snapshot_retention_invalid_setting")
    except Exception as e:
        logger.warning("snapshot_retention_setting_read_failed", error=str(e))
    return SNAPSHOT_RETENTION_MONTHS


async def cleanup_old_snapshots(ctx) -> dict:
    """Apply snapshot retention (Hapus Otomatis).

    Every snapshot from the last ``months`` months is kept; anything older is
    deleted (files + rows, transaction pointers nulled). A month is 30 days.
    Files without a DB row (crashed jobs) are swept by mtime too.
    """
    from sqlalchemy import select

    from api.app.models import Snapshot
    from api.database import AsyncSessionLocal
    from workers.critical.snapshot_worker import SNAPSHOT_DIR

    months = await _snapshot_retention_months(db_factory=AsyncSessionLocal)
    if months == 0:
        logger.info("cleanup_snapshots_disabled")
        # "Keep forever" still must not fill the disk.
        await enforce_snapshot_disk_limit(ctx)
        return {"status": "skipped", "reason": "retention is 0 (keep forever)"}

    cutoff = datetime.now(UTC) - timedelta(days=30 * months)
    logger.info("cleanup_snapshots_start", cutoff=cutoff.isoformat(), months=months)

    deleted_files = 0
    deleted_rows = 0
    try:
        snapshot_root = SNAPSHOT_DIR.resolve()

        # Orphan files (no row, e.g. crashed job) are swept by mtime.
        for filepath in SNAPSHOT_DIR.glob("*.jpg"):
            mtime = datetime.fromtimestamp(filepath.stat().st_mtime, tz=UTC)
            if mtime < cutoff:
                filepath.unlink(missing_ok=True)
                deleted_files += 1

        async with AsyncSessionLocal() as db:
            doomed = (
                await db.execute(select(Snapshot).where(Snapshot.created_at < cutoff))
            ).scalars().all()
            ids = [r.id for r in doomed]

            for row in doomed:
                path = pathlib.Path(row.file_path)
                try:
                    resolved = path.resolve()
                    # Only unlink inside the managed snapshot dir.
                    if snapshot_root in resolved.parents or resolved.parent == snapshot_root:
                        resolved.unlink(missing_ok=True)
                        deleted_files += 1
                except OSError as e:
                    logger.warning("snapshot_file_unlink_failed", path=row.file_path, error=str(e))

            deleted_rows = await _delete_snapshot_rows(db, ids)
            await db.commit()
    except Exception as e:
        logger.error("cleanup_snapshots_error", error=str(e))
        return {"status": "error", "message": str(e)}

    logger.info(
        "cleanup_snapshots_complete", deleted_files=deleted_files, deleted_rows=deleted_rows
    )
    await enforce_snapshot_disk_limit(ctx)
    return {"status": "success", "deleted_files": deleted_files, "deleted_rows": deleted_rows}


async def _delete_snapshot_rows(db, ids: list[int]) -> int:
    """Null the transaction pointers to these snapshots, then delete the rows."""
    from sqlalchemy import delete, update

    from api.app.models import ParkingTransaction, Snapshot

    if not ids:
        return 0
    await db.execute(
        update(ParkingTransaction)
        .where(ParkingTransaction.entry_snapshot_id.in_(ids))
        .values(entry_snapshot_id=None)
    )
    await db.execute(
        update(ParkingTransaction)
        .where(ParkingTransaction.exit_snapshot_id.in_(ids))
        .values(exit_snapshot_id=None)
    )
    result = await db.execute(delete(Snapshot).where(Snapshot.id.in_(ids)))
    return result.rowcount


def _disk_used_pct(path: pathlib.Path) -> float:
    """Used % of the filesystem holding ``path``, as ``df`` shows it."""
    usage = shutil.disk_usage(path)
    return 100 * usage.used / (usage.used + usage.free)


async def enforce_snapshot_disk_limit(ctx, *, db_factory=None, snapshot_dir=None) -> dict:
    """Delete the oldest snapshots while their disk is above the high-water mark.

    A full disk stops Postgres and Redis (whole site down), so above
    SNAPSHOT_DISK_HIGH_PCT the oldest files go, ignoring retention, until usage
    is below SNAPSHOT_DISK_LOW_PCT. Their rows go too (pointers nulled).
    """
    from sqlalchemy import select

    from api.app.models import Snapshot

    if snapshot_dir is None:
        from workers.critical.snapshot_worker import SNAPSHOT_DIR

        snapshot_dir = SNAPSHOT_DIR
    if db_factory is None:
        from api.database import AsyncSessionLocal

        db_factory = AsyncSessionLocal

    pct = _disk_used_pct(snapshot_dir)
    if pct <= SNAPSHOT_DISK_HIGH_PCT:
        return {"status": "ok", "disk_pct": round(pct, 1), "deleted_files": 0, "deleted_rows": 0}

    logger.warning("snapshot_disk_pressure", disk_pct=round(pct, 1))
    # Photos of cars still parked are evidence for the exit: never delete them.
    protected: set[str] = set()
    try:
        from api.app.models import ParkingTransaction

        async with db_factory() as db:
            protected = set(
                (
                    await db.execute(
                        select(Snapshot.filename)
                        .join(
                            ParkingTransaction,
                            ParkingTransaction.id == Snapshot.parking_transaction_id,
                        )
                        .where(ParkingTransaction.status == "ACTIVE")
                    )
                ).scalars().all()
            )
    except Exception as e:
        # Without the list we can't tell which photos are still needed.
        logger.error("snapshot_disk_protect_lookup_failed", error=str(e))
        return {"status": "error", "disk_pct": round(pct, 1), "deleted_files": 0, "deleted_rows": 0}

    files = [
        f
        for f in sorted(snapshot_dir.glob("*.jpg"), key=lambda f: f.stat().st_mtime)
        if f.name not in protected
    ]
    # ponytail: something other than snapshots can hold the disk above the
    # mark (backups, DB, logs); cap each run at half the deletable photos so
    # one bad hour can't wipe them all. The monitor's disk alert covers the rest.
    budget = len(files) // 2
    names: list[str] = []
    for filepath in files[:budget]:
        if _disk_used_pct(snapshot_dir) < SNAPSHOT_DISK_LOW_PCT:
            break
        filepath.unlink(missing_ok=True)
        names.append(filepath.name)
    if _disk_used_pct(snapshot_dir) >= SNAPSHOT_DISK_LOW_PCT:
        logger.error(
            "snapshot_disk_still_full",
            disk_pct=round(_disk_used_pct(snapshot_dir), 1),
            deleted_files=len(names),
        )

    deleted_rows = 0
    try:
        async with db_factory() as db:
            for i in range(0, len(names), 500):
                ids = (
                    await db.execute(
                        select(Snapshot.id).where(Snapshot.filename.in_(names[i:i + 500]))
                    )
                ).scalars().all()
                deleted_rows += await _delete_snapshot_rows(db, list(ids))
            await db.commit()
    except Exception as e:
        logger.error("snapshot_disk_rows_cleanup_failed", error=str(e))

    pct = _disk_used_pct(snapshot_dir)
    if pct >= SNAPSHOT_DISK_LOW_PCT:
        # Snapshots are gone and the disk is still full: something else
        # (Postgres, logs, backups) is eating it. Error level so the monitor pages.
        logger.error("snapshot_disk_still_full", disk_pct=round(pct, 1), deleted_files=len(names))
    else:
        logger.warning("snapshot_disk_pressure_relieved", disk_pct=round(pct, 1), deleted_files=len(names))
    return {
        "status": "success",
        "disk_pct": round(pct, 1),
        "deleted_files": len(names),
        "deleted_rows": deleted_rows,
    }


async def timeout_pending_payments(ctx) -> dict:
    """Reset PENDING e-money transactions that have been stuck too long.

    If the PASSTI reader never responds, transactions stay in PENDING forever.
    This job resets them so the operator can retry with a different payment method.
    """
    from sqlalchemy import select

    from api.app.models import ParkingTransaction
    from api.database import AsyncSessionLocal

    cutoff = datetime.now(UTC) - timedelta(minutes=PENDING_PAYMENT_TIMEOUT_MINUTES)
    logger.info("timeout_pending_start", cutoff=cutoff.isoformat())

    try:
        async with AsyncSessionLocal() as db:
            # Find stuck PENDING transactions
            result = await db.execute(
                select(ParkingTransaction).where(
                    ParkingTransaction.status == "ACTIVE",
                    ParkingTransaction.payment_method == "PENDING",
                    ParkingTransaction.updated_at < cutoff,
                )
            )
            stuck_txs = result.scalars().all()

            reset_count = 0
            for tx in stuck_txs:
                tx.payment_method = None
                tx.fee = None
                reset_count += 1
                logger.warning(
                    "pending_payment_timeout",
                    transaction_id=tx.id,
                    updated_at=tx.updated_at.isoformat() if tx.updated_at else None,
                )

            if reset_count > 0:
                await db.commit()

            logger.info("timeout_pending_complete", reset_count=reset_count)
            return {"status": "success", "reset_count": reset_count}
    except Exception as e:
        logger.error("timeout_pending_error", error=str(e))
        return {"status": "error", "message": str(e)}
