"""Deleting a user with history deactivates them instead of failing (was a 500)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from api.app.models import Gate, ParkingTransaction
from api.app.models.user import User
from api.app.services.user import delete_user


def _user() -> User:
    return User(username=f"u-{uuid.uuid4().hex[:8]}", password_hash="x", role="operator")


async def test_user_with_transactions_is_deactivated_not_deleted(db_session: AsyncSession):
    db = db_session
    gate = Gate(name="Masuk", code=f"GI-{uuid.uuid4().hex[:4]}", direction="IN")
    busy, fresh = _user(), _user()
    db.add_all([gate, busy, fresh])
    await db.commit()
    db.add(ParkingTransaction(barcode=uuid.uuid4().hex[:8], entry_time=datetime.now(UTC),
                              gate_in_id=gate.id, status="ACTIVE", operator_id=busy.id))
    await db.commit()
    busy_id, fresh_id = busy.id, fresh.id

    assert await delete_user(db, busy) is False
    kept = await db.get(User, busy_id)
    assert kept is not None and kept.is_active is False

    # A request loads its user fresh; the rollback above expired this instance.
    assert await delete_user(db, await db.get(User, fresh_id)) is True
    db.expunge_all()
    assert await db.get(User, fresh_id) is None
