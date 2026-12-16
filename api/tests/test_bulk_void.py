"""Pembersihan Tiket: bulk Batal of ACTIVE tickets in an entry window (dry run first)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest_asyncio
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.main import app
from api.app.middleware.auth import require_admin
from api.app.models import Gate, ParkingTransaction
from api.app.models.audit_log import AuditLog
from api.database import get_db


@pytest_asyncio.fixture
async def client(db_session: AsyncSession):
    async def admin(request: Request):
        return {"sub": None, "username": "owner", "role": "admin"}

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_admin] = admin
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


async def test_bulk_void_only_active_inside_window(client: AsyncClient, db_session: AsyncSession):
    db = db_session
    gate = Gate(name="Masuk", code=f"GI-{uuid.uuid4().hex[:4]}", direction="IN")
    db.add(gate)
    await db.commit()
    t0 = datetime(2025, 1, 15, 4, 0, tzinfo=UTC)  # 11:00 WIB

    def tx(minutes: int, status: str = "ACTIVE") -> ParkingTransaction:
        return ParkingTransaction(barcode=uuid.uuid4().hex[:8], entry_time=t0 + timedelta(minutes=minutes),
                                  gate_in_id=gate.id, status=status, is_lost_ticket=False,
                                  fee=3000 if status == "COMPLETED" else None)

    inside = [tx(10), tx(120)]
    paid = tx(30, "COMPLETED")
    before, after = tx(-5), tx(240)  # outside 11:00-14:00
    db.add_all([*inside, paid, before, after])
    await db.commit()
    inside_ids = [t.id for t in inside]
    others = [(paid.id, "COMPLETED"), (before.id, "ACTIVE"), (after.id, "ACTIVE")]

    body = {"entry_from": "2025-01-15T11:00:00+07:00", "entry_to": "2025-01-15T14:00:00+07:00",
            "reason": "Los Palang (Jam 11.00–14.00)"}
    r = await client.post("/api/transactions/bulk-void", json={**body, "dry_run": True})
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 2
    assert (await db.get(ParkingTransaction, inside_ids[0])).status == "ACTIVE"  # dry run changes nothing

    r = await client.post("/api/transactions/bulk-void", json={**body, "dry_run": False})
    assert r.json()["voided"] == 2
    db.expire_all()
    for tx_id in inside_ids:
        row = await db.get(ParkingTransaction, tx_id)
        assert (row.status, row.fee) == ("VOID", 0)
        assert "Los Palang" in row.notes
    for tx_id, status in others:
        assert (await db.get(ParkingTransaction, tx_id)).status == status
    audits = (await db.execute(select(AuditLog).where(
        AuditLog.action == "TRANSACTION_VOID", AuditLog.entity_id.in_([str(i) for i in inside_ids])
    ))).scalars().all()
    assert len(audits) == 2


async def test_bulk_void_rejects_future_and_inverted_ranges(client: AsyncClient):
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    r = await client.post("/api/transactions/bulk-void", json={
        "entry_from": "2025-01-15T11:00:00+07:00", "entry_to": "2025-01-15T10:00:00+07:00", "reason": "x x x"})
    assert r.status_code == 422
    r = await client.post("/api/transactions/bulk-void", json={
        "entry_from": "2026-01-01T00:00:00+07:00", "entry_to": future, "reason": "x x x"})
    assert r.status_code == 422
