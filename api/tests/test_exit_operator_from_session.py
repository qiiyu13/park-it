"""The cashier on the gate's shift session is recorded as operator, not the
shared account the booth PC is logged in with (site saw 'Administrator')."""

import uuid
from datetime import UTC, datetime

from api.app.models import Gate, ParkingTransaction, User, WorkerSession
from api.app.services.transaction import complete_exit_transaction


def _u(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6]}"


async def _setup(db, *, with_session: bool):
    admin = User(username=_u("admin"), full_name="Administrator", password_hash="x", role="admin", is_active=True)
    worker = User(username=_u("sulis"), full_name="Sulis", password_hash="x", role="operator", is_active=True)
    gate = Gate(name="Kasir", code=_u("GOUT").upper(), direction="OUT", is_active=True)
    db.add_all([admin, worker, gate])
    await db.flush()
    if with_session:
        db.add(WorkerSession(worker_id=worker.id, gate_id=gate.id, date=datetime.now(UTC).date(),
                             status="ACTIVE", started_at=datetime.now(UTC)))
    tx = ParkingTransaction(barcode=_u("T"), entry_time=datetime.now(UTC), status="ACTIVE")
    db.add(tx)
    await db.flush()
    return admin, worker, gate, tx


async def test_operator_is_shift_worker(db_session):
    admin, worker, gate, tx = await _setup(db_session, with_session=True)
    await complete_exit_transaction(db_session, tx, gate_out_id=gate.id, payment_method="CASH",
                                    fee=3000, operator_id=admin.id)
    assert tx.operator_id == worker.id


async def test_operator_falls_back_to_login_without_session(db_session):
    admin, _worker, gate, tx = await _setup(db_session, with_session=False)
    await complete_exit_transaction(db_session, tx, gate_out_id=gate.id, payment_method="CASH",
                                    fee=3000, operator_id=admin.id)
    assert tx.operator_id == admin.id
