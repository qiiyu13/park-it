"""Per-booth API keys: own booth allowed, other booth 403, legacy global key, rotate, enroll."""

import hashlib

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.main import app
from api.app.middleware.api_key import new_booth_key
from api.app.middleware.auth import require_admin
from api.app.models.gate import Gate
from api.app.models.pos import Pos
from api.database import get_db
from shared.config import get_settings

GLOBAL = "global-booth-key"


@pytest_asyncio.fixture
async def setup(db_session: AsyncSession, tmp_path, monkeypatch):
    monkeypatch.setenv("INTERNAL_API_KEY", GLOBAL)
    monkeypatch.setenv("ENROLL_TOKEN_PATH", str(tmp_path / "enroll-token"))
    get_settings.cache_clear()

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_admin] = lambda: {"sub": "1", "role": "admin"}

    b1 = Pos(name="Booth 1", code="BOOTH_01")
    b2 = Pos(name="Booth 2", code="BOOTH_02")
    db_session.add_all([b1, b2])
    await db_session.flush()
    g1 = Gate(name="Exit 1", code="GOUT-01", direction="OUT", pos_id=b1.id)
    g2 = Gate(name="Exit 2", code="GOUT-02", direction="OUT", pos_id=b2.id)
    db_session.add_all([g1, g2])
    key1 = new_booth_key(b1)
    await db_session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac, key1, b1, g1, g2, tmp_path
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def _h(key: str) -> dict:
    return {"X-API-Key": key}


async def test_own_booth_accepted(setup):
    http, key1, *_ = setup
    assert (await http.get("/api/gates/by-code/GOUT-01", headers=_h(key1))).status_code == 200
    resp = await http.post(
        "/api/pos/heartbeat", json={"booth_code": "BOOTH_01"}, headers=_h(key1)
    )
    assert resp.status_code == 200, resp.text


async def test_other_booth_forbidden(setup):
    http, key1, _, _, g2, _ = setup
    assert (await http.get("/api/gates/by-code/GOUT-02", headers=_h(key1))).status_code == 403
    resp = await http.post(
        "/api/pos/heartbeat", json={"booth_code": "BOOTH_02"}, headers=_h(key1)
    )
    assert resp.status_code == 403
    resp = await http.post(
        "/api/pos/pending-open", json={"booth_code": "BOOTH_02"}, headers=_h(key1)
    )
    assert resp.status_code == 403
    resp = await http.post(
        "/api/payments/rfid/booth",
        json={"gate_id": "GOUT-02", "gate_out_id": g2.id, "card_number": "12345678"},
        headers=_h(key1),
    )
    assert resp.status_code == 403
    resp = await http.post(
        "/api/pos/register",
        json={"booth_code": "BOOTH_01", "name": "B1", "default_gate_code": "GOUT-02"},
        headers=_h(key1),
    )
    assert resp.status_code == 403  # can't claim another booth's lane
    # own code string but another booth's gate id
    resp = await http.post(
        "/api/payments/emoney/booth-result",
        json={
            "gate_id": "GOUT-01", "gate_out_id": g2.id, "card_number": "12345678",
            "status": "SUCCESS", "deduct_amount": 1, "balance_before": 2,
            "balance_after": 1, "transaction_counter": 1,
        },
        headers=_h(key1),
    )
    assert resp.status_code == 403


async def test_global_key_still_works_and_can_be_disabled(setup, monkeypatch):
    http, *_ = setup
    assert (await http.get("/api/gates/by-code/GOUT-02", headers=_h(GLOBAL))).status_code == 200
    assert (await http.get("/api/gates/by-code/GOUT-01", headers=_h("nope"))).status_code == 403
    monkeypatch.setenv("ALLOW_GLOBAL_BOOTH_KEY", "false")
    get_settings.cache_clear()
    assert (await http.get("/api/gates/by-code/GOUT-02", headers=_h(GLOBAL))).status_code == 403


async def test_rotate_invalidates_old_key(setup):
    http, key1, b1, *_ = setup
    resp = await http.post(f"/api/pos/{b1.id}/rotate-key")
    assert resp.status_code == 200, resp.text
    new_key = resp.json()["api_key"]
    assert new_key != key1
    assert (await http.get("/api/gates/by-code/GOUT-01", headers=_h(key1))).status_code == 403
    assert (await http.get("/api/gates/by-code/GOUT-01", headers=_h(new_key))).status_code == 200


async def test_enroll_issues_booth_key_storing_only_hash(setup, db_session: AsyncSession):
    http, _, _, _, _, tmp_path = setup
    (tmp_path / "enroll-token").write_text("ABCDEF123456", encoding="utf-8")

    resp = await http.post(
        "/api/setup/enroll", json={"token": "ABCDEF123456", "booth_code": "BOOTH_03"}
    )
    assert resp.status_code == 200, resp.text
    key = resp.json()["internal_api_key"]
    assert key and key != GLOBAL
    pos = (await db_session.execute(select(Pos).where(Pos.code == "BOOTH_03"))).scalar_one()
    assert pos.api_key_hash == hashlib.sha256(key.encode()).hexdigest()
    assert key not in str(pos.__dict__)
    resp = await http.post(
        "/api/pos/heartbeat", json={"booth_code": "BOOTH_03"}, headers=_h(key)
    )
    assert resp.status_code == 200

    legacy = await http.post("/api/setup/enroll", json={"token": "ABCDEF123456"})
    assert legacy.json()["internal_api_key"] == GLOBAL
