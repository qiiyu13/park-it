"""Every manual open photographs the lane and links the photo to its log row."""

import uuid
from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from api.app.main import app
from api.app.models.gate import Gate
from api.app.models.manual_open_log import ManualOpenLog
from api.app.models.snapshot import Snapshot
from api.app.models.user import User
from api.app.utils.password import hash_password
from api.database import get_db


async def test_supervisor_manual_open_requests_photo(db_session):
    sup = User(username=f"sup-{uuid.uuid4().hex[:6]}", full_name="Sup", role="supervisor",
               password_hash=hash_password("rahasia123"), is_active=True)
    gate = Gate(name="Masuk", code=f"G-{uuid.uuid4().hex[:6].upper()}", direction="IN", is_active=True)
    db_session.add_all([sup, gate])
    await db_session.commit()

    def override_get_db():
        yield db_session

    from api.app.middleware import auth as auth_module

    async def mock_user(request):
        return {"sub": str(sup.id), "username": sup.username, "role": "operator"}

    original = auth_module.get_current_user
    auth_module.get_current_user = mock_user
    app.dependency_overrides[get_db] = override_get_db
    try:
        with patch("api.app.routes.gates_unified.publish_command", new_callable=AsyncMock) as pub, \
             patch("api.app.routes.gates_unified.enqueue_snapshots_for_gate", new_callable=AsyncMock) as snap:
            pub.return_value = "1-0"
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                r = await ac.post(f"/api/gates/{gate.id}/manual-open",
                                  json={"username": sup.username, "password": "rahasia123", "reason": "Uji Palang (Teknisi)"})
    finally:
        app.dependency_overrides.clear()
        auth_module.get_current_user = original

    assert r.status_code == 200
    log = (await db_session.execute(select(ManualOpenLog).where(ManualOpenLog.gate_id == gate.id))).scalar_one()
    snap.assert_awaited_once()
    args, kwargs = snap.call_args
    assert (args[1], args[2], args[3]) == (gate.code, None, "manual")
    assert kwargs["manual_open_log_id"] == log.id


async def test_worker_links_first_photo_to_log(db_session, monkeypatch):
    from workers.critical import snapshot_worker

    user = User(username=f"u-{uuid.uuid4().hex[:6]}", full_name="U", role="admin",
                password_hash="x", is_active=True)
    gate = Gate(name="Masuk", code=f"G-{uuid.uuid4().hex[:6].upper()}", direction="IN", is_active=True)
    db_session.add_all([user, gate])
    await db_session.flush()
    log = ManualOpenLog(gate_id=gate.id, gate_type="in", opened_by=user.id, reason="uji")
    db_session.add(log)
    await db_session.commit()

    # The worker opens its own session; point it at the test session.
    class _Ctx:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr("api.database.AsyncSessionLocal", lambda: _Ctx())
    first = await snapshot_worker._save_snapshot_record(
        gate_id=gate.code, filename="a.jpg", filepath="/tmp/a.jpg", file_size=1,
        snapshot_type="manual", transaction_id=None, camera_label="cam1", manual_open_log_id=log.id,
    )
    second = await snapshot_worker._save_snapshot_record(
        gate_id=gate.code, filename="b.jpg", filepath="/tmp/b.jpg", file_size=1,
        snapshot_type="manual", transaction_id=None, camera_label="cam2", manual_open_log_id=log.id,
    )
    await db_session.refresh(log)
    assert first and second and log.snapshot_id == first
    snap = await db_session.get(Snapshot, first)
    assert (snap.snapshot_type, snap.parking_transaction_id) == ("manual", None)
