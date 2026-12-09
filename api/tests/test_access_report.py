"""Access log / gate activity: guest vs member, entry gate by entry, exit gate by exit."""

import io
import uuid
from datetime import UTC, datetime, timedelta

import openpyxl
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.models import Gate, Member, ParkingTransaction
from api.app.services import access_report as ar


async def test_access_log_and_activity(db_session: AsyncSession):
    db = db_session
    gin = Gate(name="Masuk A", code=f"GI-{uuid.uuid4().hex[:4]}", direction="IN")
    gout = Gate(name="Keluar A", code=f"GO-{uuid.uuid4().hex[:4]}", direction="OUT")
    member = Member(name="Member Satu", card_number=uuid.uuid4().hex[:10])
    db.add_all([gin, gout, member])
    await db.commit()

    now = datetime(2031, 3, 10, 5, 0, tzinfo=UTC)
    db.add_all([
        ParkingTransaction(barcode="T1", entry_time=now, gate_in_id=gin.id, status="ACTIVE"),
        ParkingTransaction(barcode="T2", entry_time=now, gate_in_id=gin.id, gate_out_id=gout.id,
                           exit_time=now + timedelta(hours=2), status="COMPLETED", fee=3000),
        ParkingTransaction(card_number=member.card_number, member_id=member.id, entry_time=now,
                           gate_in_id=gin.id, status="ACTIVE"),
        ParkingTransaction(barcode="OLD", entry_time=now - timedelta(days=5), gate_in_id=gin.id,
                           status="ACTIVE"),
    ])
    await db.commit()
    start, end = now - timedelta(hours=1), now + timedelta(hours=5)

    everyone = await ar.access_log(db, start, end, gate_id=gin.id)
    assert everyone["total"] == 3
    members = await ar.access_log(db, start, end, gate_id=gin.id, kind="member")
    assert [(r["member_name"], r["is_member"]) for r in members["items"]] == [("Member Satu", True)]
    exits = await ar.access_log(db, start, end, gate_id=gout.id, kind="guest")
    assert [r["ticket"] for r in exits["items"]] == ["T2"]

    activity = {r["gate_id"]: r for r in (await ar.gate_activity(db, start, end))["items"]}
    assert (activity[gin.id]["guest"], activity[gin.id]["member"]) == (2, 1)
    assert (activity[gout.id]["guest"], activity[gout.id]["member"]) == (1, 0)

    wb = openpyxl.load_workbook(io.BytesIO(ar.access_log_xlsx(everyone, "Log")))
    ws = wb.active
    # 4-row title block, 3-row KPI strip, header, 3 vehicles, total row (formulas).
    assert ws.max_row == 4 + 3 + 1 + 3 + 1
    assert ws.cell(8, 2).value == "Tiket / Kartu"
    assert ws.cell(ws.max_row, 2).value == '="JUMLAH ("&SUBTOTAL(103,B9:B11)&" kendaraan)"'
    assert list(ws.tables.values())[0].ref == "A8:K11"


async def test_audit_log_list_serialises(db_session: AsyncSession):
    from httpx import ASGITransport, AsyncClient

    from api.app.main import app
    from api.app.middleware.auth import require_admin
    from api.app.models import AuditLog
    from api.database import get_db

    db_session.add(AuditLog(username="petugasa", action="LOGIN", details={"ok": True}))
    await db_session.commit()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[require_admin] = lambda: {"sub": "1", "role": "admin"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            resp = await c.get("/api/audit-logs", params={"limit": 5})
    finally:
        app.dependency_overrides.clear()
    assert resp.status_code == 200
    assert resp.json()["items"][0]["action"] == "LOGIN"
