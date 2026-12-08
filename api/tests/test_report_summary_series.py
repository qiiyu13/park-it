"""Chart data for the summary tab: zero-filled days, revenue on the payment day."""

import uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo

from httpx import ASGITransport, AsyncClient

from api.app.main import app
from api.app.middleware.auth import require_admin
from api.app.models import ParkingTransaction, VehicleType
from api.database import get_db

JKT = ZoneInfo("Asia/Jakarta")


def _u() -> str:
    return uuid.uuid4().hex[:8]


async def test_series_shapes_and_totals(db_session):
    vt = VehicleType(name=f"Mobil-{_u()}", code=f"M{_u()}"[:10], base_tariff=3000)
    db_session.add(vt)
    await db_session.flush()
    day1, day3 = date(2031, 3, 1), date(2031, 3, 3)
    at = lambda d, h: datetime(d.year, d.month, d.day, h, 15, tzinfo=JKT)  # noqa: E731
    db_session.add_all([
        # In day 1 at 08:15, paid day 1 at 09:15.
        ParkingTransaction(barcode=_u(), vehicle_type_id=vt.id, entry_time=at(day1, 8),
                           exit_time=at(day1, 9), status="COMPLETED", fee=3000),
        # In day 1 at 23:15, paid day 3 at 01:15: revenue belongs to day 3.
        ParkingTransaction(barcode=_u(), vehicle_type_id=vt.id, entry_time=at(day1, 23),
                           exit_time=at(day3, 1), status="COMPLETED", fee=5000),
        # Still parked: an entry, no exit, no revenue.
        ParkingTransaction(barcode=_u(), vehicle_type_id=vt.id, entry_time=at(day3, 8), status="ACTIVE"),
    ])
    await db_session.commit()

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_admin] = lambda: {"sub": "1", "role": "admin"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.get("/api/reports/summary/series", params={"date_from": "2031-03-01", "date_to": "2031-03-03"})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200
    data = r.json()
    assert [d["date"] for d in data["daily"]] == ["2031-03-01", "2031-03-02", "2031-03-03"]
    assert [d["revenue"] for d in data["daily"]] == [3000, 0, 5000]
    assert [d["entries"] for d in data["daily"]] == [2, 0, 1]
    assert [d["exits"] for d in data["daily"]] == [1, 0, 1]
    hourly = {h["hour"]: h for h in data["hourly"]}
    assert len(hourly) == 24
    assert (hourly[8]["entries"], hourly[23]["entries"], hourly[9]["exits"], hourly[1]["exits"]) == (2, 1, 1, 1)
    mine = [t for t in data["by_vehicle_type"] if t["name"] == vt.name]
    assert mine == [{"name": vt.name, "count": 2, "revenue": 8000}]
