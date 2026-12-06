"""Server-hosted booth: the POS opened on the server PC itself (localhost)
must resolve to the booth whose IP belongs to that PC, not any booth."""

import uuid

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.main import app
from api.app.middleware.auth import require_auth, require_operator
from api.app.models import Pos
from api.app.routes.pos import _is_local_address
from api.database import get_db


def test_is_local_address():
    assert _is_local_address("127.0.0.2") is True
    assert _is_local_address("203.0.113.9") is False
    assert _is_local_address(None) is False


async def test_localhost_gets_the_booth_on_this_machine(db_session: AsyncSession):
    remote = Pos(name="Keluar Motor", code=f"B{uuid.uuid4().hex[:5]}", ip_address="203.0.113.81")
    local = Pos(name="Keluar Mobil", code=f"B{uuid.uuid4().hex[:5]}", ip_address="127.0.0.2")
    db_session.add_all([remote, local])
    await db_session.commit()

    user = {"sub": "1", "role": "operator"}
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[require_operator] = lambda: user
    app.dependency_overrides[require_auth] = lambda: user
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            resp = await c.get("/api/pos/by-ip")
    finally:
        app.dependency_overrides.clear()
    assert resp.status_code == 200
    assert resp.json()["code"] == local.code
