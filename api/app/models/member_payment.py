"""Member payment (paid membership extension) model."""

from datetime import date

from sqlalchemy import BigInteger, Boolean, Date, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from api.app.models.base import Base, IntPKMixin, TimestampMixin


class MemberPayment(Base, IntPKMixin, TimestampMixin):
    """One membership fee payment; extends the member's valid_until."""

    __tablename__ = "member_payments"
    __table_args__ = (Index("ix_member_payments_created_at", "created_at"),)

    # SET NULL + member snapshot: deleting a member must not delete revenue, and a
    # reprinted receipt shows what was paid for even after the member is edited.
    member_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("members.id", ondelete="SET NULL"), nullable=True, index=True
    )
    member_name: Mapped[str] = mapped_column(String(100), nullable=False)
    card_number: Mapped[str] = mapped_column(String(32), nullable=False)
    plate_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    vehicle_type_name: Mapped[str | None] = mapped_column(String(50), nullable=True)
    receipt_no: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    months: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    payment_method: Mapped[str] = mapped_column(String(20), default="CASH", nullable=False)
    period_from: Mapped[date] = mapped_column(Date, nullable=False)
    period_to: Mapped[date] = mapped_column(Date, nullable=False)
    operator_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id"), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_void: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    void_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:
        return f"<MemberPayment(id={self.id}, receipt={self.receipt_no})>"
