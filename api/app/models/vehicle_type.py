"""Vehicle type model."""

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from api.app.models.base import Base, IntPKMixin, TimestampMixin


class VehicleType(Base, IntPKMixin, TimestampMixin):
    """Vehicle type with tariff configuration."""

    __tablename__ = "vehicle_types"

    name: Mapped[str] = mapped_column(String(50), nullable=False)
    code: Mapped[str] = mapped_column(String(10), unique=True, nullable=False)

    # Tariff settings
    base_tariff: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )  # in IDR
    hourly_rate: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )  # per hour after first
    max_daily_cap: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )  # max per day
    lost_ticket_penalty: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )

    # Overnight mode
    overnight_mode: Mapped[str] = mapped_column(
        String(20),
        default="none",
        nullable=False,
    )  # midnight, 24h, none (only used by progressive)
    overnight_tariff: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )

    # Pricing mode: "flat" (one fixed fee per visit) or "progressive"
    # (base_tariff for the first first_block_hours, then hourly_rate per
    # started step_hours). Legacy "hourly" rows are folded into progressive.
    tariff_mode: Mapped[str] = mapped_column(
        String(20), default="flat", server_default="hourly", nullable=False
    )
    first_block_hours: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    step_hours: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )

    # Paid membership fee per month (0 = no fee configured).
    member_monthly_fee: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )

    # Stays at or under this many minutes are free (0 = pay from minute one).
    grace_period_minutes: Mapped[int] = mapped_column(
        Integer, default=15, server_default="15", nullable=False
    )

    def __repr__(self) -> str:
        return f"<VehicleType(id={self.id}, name={self.name}, code={self.code})>"
