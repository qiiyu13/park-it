"""POS (booth) model for exit gate operator stations."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.app.models.base import Base, IntPKMixin, TimestampMixin


class Pos(Base, IntPKMixin, TimestampMixin):
    """Point of Sale booth configuration."""

    __tablename__ = "pos"

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)

    # Assigned gate for this booth (OUT gates only).
    # use_alter breaks the gates↔pos circular FK so SQLAlchemy can topo-sort
    # CREATE/DROP table order. The constraint is added/dropped via ALTER TABLE
    # after both tables already exist.
    default_gate_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("gates.id", name="fk_pos_default_gate_id", use_alter=True),
        nullable=True,
    )

    # Booth peripherals configuration
    booth_peripherals: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # sha256 hex of this booth's X-API-Key (the key itself is shown once).
    api_key_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)

    # Liveness — booth_bridge POSTs /api/pos/heartbeat every 15s. Admin UI
    # treats now() - last_seen_at > 60s as stale, > 5m as offline.
    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_status: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    # Relationships
    gates: Mapped[list["Gate"]] = relationship("Gate", back_populates="pos", foreign_keys="Gate.pos_id")
    default_gate: Mapped["Gate | None"] = relationship("Gate", foreign_keys=[default_gate_id], lazy="selectin")

    def __repr__(self) -> str:
        return f"<Pos(id={self.id}, name={self.name}, ip={self.ip_address})>"

    def get_peripheral(self, key: str) -> dict:
        return self.booth_peripherals.get(key, {})

    def is_peripheral_enabled(self, key: str) -> bool:
        return self.get_peripheral(key).get("enabled", False)
