"""Tests for member Excel import/export."""

import io
from datetime import date, datetime

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.main import app
from api.app.models.member import Member
from api.app.models.vehicle_type import VehicleType
from api.database import get_db

HEADERS = ["No. Kartu", "Nama", "Plat", "Jenis Kendaraan", "Telepon", "Email", "Alamat",
           "Aktif", "Berlaku Dari", "Berlaku Sampai", "Catatan"]


@pytest_asyncio.fixture
async def client(db_session: AsyncSession):
    from api.app.middleware.auth import require_admin

    def override_get_db():
        yield db_session

    async def mock_require_admin():
        return {"sub": "1", "username": "admin", "role": "admin"}

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_admin] = mock_require_admin
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def motor(db_session: AsyncSession) -> VehicleType:
    vt = VehicleType(name="Motor", code="MTR", base_tariff=2000, hourly_rate=1000,
                     max_daily_cap=15000)
    db_session.add(vt)
    await db_session.commit()
    await db_session.refresh(vt)
    return vt


def _xlsx(rows: list[list]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(HEADERS)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def _import(client: AsyncClient, content: bytes, dry_run: bool):
    return await client.post(
        f"/api/members/excel/import?dry_run={str(dry_run).lower()}",
        files={"file": ("m.xlsx", content, "application/octet-stream")},
    )


async def _members(db: AsyncSession) -> dict[str, Member]:
    db.expire_all()
    return {m.card_number: m for m in (await db.execute(select(Member))).scalars().all()}


async def test_export_import_round_trip(client, db_session, motor):
    db_session.add(Member(card_number="0042", name="Ani", vehicle_type_id=motor.id,
                          valid_from=date(2026, 1, 1), valid_until=date(2026, 12, 31)))
    await db_session.commit()

    resp = await client.get("/api/members/excel/export")
    assert resp.status_code == 200
    ws = load_workbook(io.BytesIO(resp.content)).active
    assert [c.value for c in ws[1]] == HEADERS
    assert ws["A2"].value == "0042"
    assert ws["I2"].value == datetime(2026, 1, 1)

    # Edit the export: rename the existing member, add a new one.
    ws["B2"] = "Ani Baru"
    ws.append(["0099", "Budi", "B1A", "mtr", None, None, None, "Tidak", "01/02/2026",
               "2026-03-01", None])
    buf = io.BytesIO()
    ws.parent.save(buf)

    resp = await _import(client, buf.getvalue(), dry_run=False)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["created"], body["updated"], body["errors"]) == (1, 1, [])

    members = await _members(db_session)
    assert members["0042"].name == "Ani Baru"
    assert members["0042"].valid_until == date(2026, 12, 31)
    budi = members["0099"]
    assert budi.vehicle_type_id == motor.id
    assert budi.is_active is False
    assert (budi.valid_from, budi.valid_until) == (date(2026, 2, 1), date(2026, 3, 1))


async def test_numeric_card_cells(client, db_session):
    content = _xlsx([[1234567890.0, "A"], [98765, "B"], ["00777", "C"]])
    resp = await _import(client, content, dry_run=False)
    assert resp.status_code == 200, resp.text
    assert set(await _members(db_session)) == {"1234567890", "98765", "00777"}


async def test_unknown_vehicle_type_and_duplicate(client, db_session, motor):
    content = _xlsx([
        ["1", "A", None, "Truk"],
        ["2", "B"],
        [None],
        ["2", "C"],
        [None, "D"],
        ["3", "E", None, None, None, None, None, "Ya", "10/05/2026", "01/05/2026"],
    ])
    resp = await _import(client, content, dry_run=True)
    assert resp.status_code == 200
    body = resp.json()
    assert body["skipped_blank"] == 1
    assert body["total"] == 5
    assert {e["row"] for e in body["errors"]} == {2, 5, 6, 7}
    assert "Truk" in body["errors"][0]["message"]
    assert "duplikat" in body["errors"][1]["message"]


async def test_dry_run_writes_nothing(client, db_session):
    resp = await _import(client, _xlsx([["1", "A"]]), dry_run=True)
    assert resp.json()["created"] == 1
    assert await _members(db_session) == {}


async def test_errors_reject_whole_file(client, db_session):
    resp = await _import(client, _xlsx([["1", "A"], ["2", None]]), dry_run=False)
    assert resp.status_code == 400
    assert resp.json()["detail"]["errors"][0]["row"] == 3
    assert await _members(db_session) == {}


async def test_template_downloads(client, motor):
    resp = await client.get("/api/members/excel/template")
    assert resp.status_code == 200
    wb = load_workbook(io.BytesIO(resp.content))
    assert wb.sheetnames == ["Member", "Petunjuk", "Daftar"]  # Daftar: hidden dropdown list
    assert wb["Member"]["D2"].value == "Motor"
    assert wb["Member"].column_dimensions["A"].number_format == "@"
