"""Paid membership: period math, amount rules, receipts, void, revenue reports, locking."""

import asyncio
import inspect
import io
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import openpyxl
import pytest
import pytest_asyncio
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.app.main import app
from api.app.middleware.auth import require_admin, require_operator
from api.app.models import Member, MemberPayment, VehicleType
from api.app.routes.member_payments import membership_period, void_payment
from api.app.services import revenue_report as rr
from api.database import get_db

TZ = ZoneInfo("Asia/Jakarta")
ROLE = {"role": "admin"}


@pytest.mark.parametrize(
    ("today", "valid_until", "months", "expected"),
    [
        # Still valid: continue the day after valid_until.
        (date(2027, 1, 10), date(2027, 1, 31), 1, (date(2027, 2, 1), date(2027, 2, 28))),
        # Expired: start today.
        (date(2027, 3, 10), date(2027, 1, 31), 1, (date(2027, 3, 10), date(2027, 4, 9))),
        (date(2027, 3, 10), None, 3, (date(2027, 3, 10), date(2027, 6, 9))),
        # Valid until today -> tomorrow.
        (date(2027, 3, 10), date(2027, 3, 10), 1, (date(2027, 3, 11), date(2027, 4, 10))),
        # Month end: 31 Jan + 1 month covers February, leap or not.
        (date(2027, 1, 31), None, 1, (date(2027, 1, 31), date(2027, 2, 28))),
        (date(2028, 1, 31), None, 1, (date(2028, 1, 31), date(2028, 2, 29))),
        (date(2027, 1, 1), None, 12, (date(2027, 1, 1), date(2027, 12, 31))),
    ],
)
def test_membership_period(today, valid_until, months, expected):
    assert membership_period(today, valid_until, months) == expected


def _today() -> date:
    return datetime.now(TZ).date()


async def _member(db: AsyncSession, fee: int, valid_until: date | None = None) -> Member:
    vt = VehicleType(name="Motor", code=f"M{uuid.uuid4().hex[:5]}", member_monthly_fee=fee)
    db.add(vt)
    await db.flush()
    m = Member(card_number=uuid.uuid4().hex[:10], name="Budi", plate_number="B 1 AB",
               vehicle_type_id=vt.id, valid_until=valid_until)
    db.add(m)
    await db.commit()
    return m


def _override_auth():
    async def mock(request: Request):
        return {"sub": None, "username": ROLE["role"], "role": ROLE["role"]}

    app.dependency_overrides[require_admin] = mock
    app.dependency_overrides[require_operator] = mock


@pytest_asyncio.fixture
async def client(db_session: AsyncSession):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    _override_auth()
    ROLE["role"] = "admin"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


async def test_payment_extends_and_prints(client: AsyncClient, db_session: AsyncSession):
    today = _today()
    m = await _member(db_session, 50000, valid_until=today + timedelta(days=5))
    r = await client.post(f"/api/members/{m.id}/payments", json={"months": 3})
    assert r.status_code == 200, r.text
    body = r.json()
    start = today + timedelta(days=6)
    assert body["amount"] == 150000
    assert body["period_from"] == start.isoformat()
    assert body["receipt_no"] == f"MBR-{today:%y%m%d}-0001"
    assert (body["member_name"], body["plate_number"], body["vehicle_type"]) == (
        "Budi", "B 1 AB", "Motor"
    )
    await db_session.refresh(m)
    assert m.valid_until.isoformat() == body["period_to"]
    assert m.is_active and m.valid_from == start

    r2 = await client.post(f"/api/members/{m.id}/payments", json={"months": 1})
    assert r2.json()["receipt_no"] == f"MBR-{today:%y%m%d}-0002"
    assert r2.json()["period_from"] == (
        date.fromisoformat(body["period_to"]) + timedelta(days=1)
    ).isoformat()
    history = (await client.get(f"/api/members/{m.id}/payments")).json()
    assert [h["receipt_no"][-4:] for h in history] == ["0002", "0001"]


async def test_amount_rules(client: AsyncClient, db_session: AsyncSession):
    paid = await _member(db_session, 40000)
    free = await _member(db_session, 0)

    ROLE["role"] = "operator"
    r = await client.post(f"/api/members/{paid.id}/payments", json={"months": 1, "amount": 1})
    assert r.status_code == 403
    r = await client.post(f"/api/members/{paid.id}/payments", json={"months": 2, "amount": 80000})
    assert r.status_code == 200 and r.json()["amount"] == 80000
    # Fee not configured: operators cannot slip a free (amount 0) extension through.
    for payload in ({"months": 1}, {"months": 1, "amount": 0}, {"months": 1, "amount": 5000}):
        r = await client.post(f"/api/members/{free.id}/payments", json=payload)
        assert r.status_code == 422, payload

    ROLE["role"] = "admin"
    r = await client.post(f"/api/members/{free.id}/payments", json={"months": 1})
    assert r.status_code == 422
    r = await client.post(f"/api/members/{free.id}/payments", json={"months": 1, "amount": 25000})
    assert r.status_code == 200 and r.json()["amount"] == 25000
    r = await client.post(f"/api/members/{paid.id}/payments", json={"months": 1, "amount": 1})
    assert r.status_code == 200 and r.json()["amount"] == 1
    r = await client.post(f"/api/members/{paid.id}/payments", json={"months": 25})
    assert r.status_code == 422


async def test_void_rolls_back_latest_only(client: AsyncClient, db_session: AsyncSession):
    m = await _member(db_session, 10000)
    first = (await client.post(f"/api/members/{m.id}/payments", json={"months": 1})).json()
    second = (await client.post(f"/api/members/{m.id}/payments", json={"months": 1})).json()

    # Void is admin-only (the auth mocks here ignore roles, so check the dependency).
    assert inspect.signature(void_payment).parameters["user"].default.dependency is require_admin

    # Older payment: validity left alone.
    r = await client.post(f"/api/member-payments/{first['id']}/void", json={"reason": "salah"})
    assert r.status_code == 200 and r.json()["validity_adjusted"] is False
    await db_session.refresh(m)
    assert m.valid_until.isoformat() == second["period_to"]
    # Latest payment: rolled back to the day before its period.
    r = await client.post(f"/api/member-payments/{second['id']}/void", json={"reason": "salah"})
    assert r.json()["validity_adjusted"] is True
    await db_session.refresh(m)
    assert m.valid_until == date.fromisoformat(second["period_from"]) - timedelta(days=1)
    r = await client.post(f"/api/member-payments/{second['id']}/void", json={"reason": "x"})
    assert r.status_code == 409

    today = _today().isoformat()
    listing = (await client.get(
        f"/api/member-payments?date_from={today}&date_to={today}"
    )).json()
    assert len(listing["items"]) == 2
    assert (listing["total_count"], listing["total_amount"]) == (0, 0)
    r = await client.get(f"/api/member-payments/export?date_from={today}&date_to={today}")
    assert r.status_code == 200
    assert openpyxl.load_workbook(io.BytesIO(r.content)).sheetnames == ["Pembayaran Member"]


async def test_membership_revenue_is_separate(client: AsyncClient, db_session: AsyncSession):
    db = db_session
    m = await _member(db, 50000)

    def pay(local: datetime, amount: int, void: bool = False) -> MemberPayment:
        return MemberPayment(
            member_id=m.id, member_name=m.name, card_number=m.card_number,
            receipt_no=uuid.uuid4().hex[:12], months=1, amount=amount, payment_method="CASH",
            period_from=local.date(), period_to=local.date(), is_void=void,
            created_at=local.replace(tzinfo=TZ),
        )

    db.add_all([
        pay(datetime(2031, 5, 1, 0, 30), 50000),   # 1 May local (30 April UTC)
        pay(datetime(2031, 5, 1, 9), 100000),
        pay(datetime(2031, 5, 2, 9), 70000, void=True),
        pay(datetime(2031, 6, 1, 9), 99999),
    ])
    await db.commit()

    daily = await rr.daily_report(db, 2031, 5)
    assert daily["total"] == 0  # parking total untouched
    ms = daily["membership"]
    assert (ms["count"], ms["total"]) == (2, 150000)
    assert ms["days"][0] == {"date": "2031-05-01", "count": 2, "total": 150000}
    assert ms["days"][1]["total"] == 0
    wb = openpyxl.load_workbook(io.BytesIO(rr.daily_xlsx(daily, "Site")))
    assert "Iuran Member" in wb.sheetnames

    r = await client.get("/api/reports/summary?date_from=2031-05-01&date_to=2031-05-31")
    body = r.json()
    assert (body["membership_revenue"], body["membership_payments"]) == (150000, 2)
    assert body["total_revenue"] == 0


async def test_concurrent_double_submit_extends_twice_contiguously(engine):
    """Two simultaneous submits serialise on the member row lock and receipt lock."""
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with sessions() as db:
        m = await _member(db, 30000)

    async def fresh_db():
        async with sessions() as s:
            yield s

    app.dependency_overrides[get_db] = fresh_db
    _override_auth()
    ROLE["role"] = "operator"
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            a, b = await asyncio.gather(
                ac.post(f"/api/members/{m.id}/payments", json={"months": 1}),
                ac.post(f"/api/members/{m.id}/payments", json={"months": 1}),
            )
    finally:
        app.dependency_overrides.clear()
    assert a.status_code == b.status_code == 200, (a.text, b.text)
    first, second = sorted((a.json(), b.json()), key=lambda x: x["period_from"])
    assert date.fromisoformat(second["period_from"]) == (
        date.fromisoformat(first["period_to"]) + timedelta(days=1)
    )
    assert sorted(x["receipt_no"][-4:] for x in (first, second)) == ["0001", "0002"]
    async with sessions() as db:
        member = await db.get(Member, m.id)
        assert member.valid_until.isoformat() == second["period_to"]
