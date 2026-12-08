"""Monitor Gerbang: one card per gate with name, today's count and booth status."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.main import app
from api.app.middleware.auth import require_auth
from api.app.models import Gate, ParkingTransaction, Pos
from api.database import get_db


def _code(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6].upper()}"


@pytest.mark.asyncio
async def test_heartbeat_has_name_counts_and_booth_status(db_session: AsyncSession):
    pos = Pos(
        code=_code("B"), name="Booth", ip_address="10.9.9.9", is_active=True,
        last_seen_at=datetime.now(UTC),
        last_status={"gate_connected": False, "rfid_connected": True},
    )
    db_session.add(pos)
    await db_session.flush()
    gin = Gate(name="Pintu Masuk Uji", code=_code("GI"), direction="IN", is_active=True)
    gout = Gate(name="Pintu Keluar Uji", code=_code("GO"), direction="OUT", is_active=True,
                pos_id=pos.id)
    db_session.add_all([gin, gout])
    await db_session.flush()
    now = datetime.now(UTC)
    db_session.add_all([
        ParkingTransaction(barcode=_code("T"), gate_in_id=gin.id, entry_time=now, status="ACTIVE"),
        ParkingTransaction(barcode=_code("T"), gate_in_id=gin.id, gate_out_id=gout.id,
                           entry_time=now, exit_time=now, status="COMPLETED"),
        # Yesterday: not counted.
        ParkingTransaction(barcode=_code("T"), gate_in_id=gin.id,
                           entry_time=now - timedelta(days=2), status="ACTIVE"),
    ])
    await db_session.commit()

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_auth] = lambda: {"sub": "1", "role": "operator"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            gates = (await ac.get("/api/gates/status/heartbeat")).json()["gates"]
    finally:
        app.dependency_overrides.clear()

    by_code = {g["code"]: g for g in gates}
    assert by_code[gin.code]["name"] == "Pintu Masuk Uji"
    assert by_code[gin.code]["today_count"] == 2
    out = by_code[gout.code]
    assert (out["today_count"], out["online"]) == (1, True)
    assert (out["relay_present"], out["rfid_connected"]) == (False, True)
