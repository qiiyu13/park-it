"""Revenue report: day x shift x vehicle type, night shift date, tax, Excel."""

import io
import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import openpyxl
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.models import Gate, ParkingTransaction, Setting, Shift, User, VehicleType
from api.app.models.worker_session import WorkerSession
from api.app.services import revenue_report as rr

TZ = ZoneInfo("Asia/Jakarta")


async def test_daily_and_yearly(db_session: AsyncSession):
    db = db_session
    gate = Gate(name="Pos Depan", code=f"GO-{uuid.uuid4().hex[:4]}", direction="OUT")
    mobil = VehicleType(name="Mobil", code=f"C{uuid.uuid4().hex[:4]}", base_tariff=3000,
                        hourly_rate=0, max_daily_cap=0)
    motor = VehicleType(name="Motor", code=f"M{uuid.uuid4().hex[:4]}", base_tariff=2000,
                        hourly_rate=0, max_daily_cap=0)
    pagi = Shift(name="Pagi", code=f"P{uuid.uuid4().hex[:4]}", start_time=time(6), end_time=time(14))
    malam = Shift(name="Malam", code=f"N{uuid.uuid4().hex[:4]}", start_time=time(22), end_time=time(6))
    worker = User(username=f"w-{uuid.uuid4().hex[:6]}", full_name="Aldi", role="operator",
                  password_hash="x")
    db.add_all([gate, mobil, motor, pagi, malam, worker])
    db.add(Setting(key="parking_tax_percent", value="10", value_type="string", label="Pajak"))
    await db.commit()

    def paid(local: datetime, vt: VehicleType, fee: int, shift: Shift) -> ParkingTransaction:
        exit_time = local.replace(tzinfo=TZ)
        return ParkingTransaction(
            barcode=uuid.uuid4().hex[:10], entry_time=exit_time - timedelta(hours=1),
            exit_time=exit_time, gate_out_id=gate.id, vehicle_type_id=vt.id,
            fee=fee, paid_amount=fee, status="COMPLETED", shift_id=shift.id,
        )

    db.add_all([
        paid(datetime(2031, 5, 1, 8), mobil, 3000, pagi),
        paid(datetime(2031, 5, 1, 9), motor, 2000, pagi),
        paid(datetime(2031, 5, 1, 23), motor, 2000, malam),
        paid(datetime(2031, 5, 2, 2), mobil, 3000, malam),     # night of the 1st
        paid(datetime(2031, 6, 1, 1), motor, 2000, malam),     # night of 31 May
        paid(datetime(2031, 5, 1, 0, 30), mobil, 9999, malam),  # night of 30 April
        WorkerSession(shift_id=pagi.id, worker_id=worker.id, gate_id=gate.id,
                      date=date(2031, 5, 1), status="COMPLETED",
                      started_at=datetime(2031, 5, 1, 6, tzinfo=TZ)),
    ])
    await db.commit()

    daily = await rr.daily_report(db, 2031, 5)
    [g] = [g for g in daily["gates"] if g["id"] == gate.id]
    day1 = {s["shift_name"]: s for s in g["days"][0]["shifts"]}
    assert (day1["Pagi"]["counts"], day1["Pagi"]["workers"]) == (
        {str(mobil.id): 1, str(motor.id): 1}, ["Aldi"]
    )
    assert day1["Malam"]["counts"] == {str(mobil.id): 1, str(motor.id): 1}
    assert g["days"][0]["total"] == 10000
    assert g["days"][30]["total"] == 2000
    assert g["total"] == 12000  # the 30 April night is not in May

    yearly = await rr.yearly_report(db, 2031)
    may = yearly["months"][4]
    assert (may["total"], may["tax"]) == (12000, 1200)
    assert yearly["months"][3]["total"] == 9999

    wb = openpyxl.load_workbook(io.BytesIO(rr.daily_xlsx(daily, "Site")))
    assert "Pos Depan" in wb.sheetnames
    wb = openpyxl.load_workbook(io.BytesIO(rr.yearly_xlsx(yearly, "Site")))
    assert wb.sheetnames == ["Rekap", "Kunjungan"]
