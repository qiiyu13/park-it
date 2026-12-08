"""member_payments + vehicle_types.member_monthly_fee (paid membership)

Revision ID: d7f3a1c8e205
Revises: c2e5a7b9d104
"""

import sqlalchemy as sa
from alembic import op

revision: str = "d7f3a1c8e205"
down_revision: str | None = "c2e5a7b9d104"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "vehicle_types",
        sa.Column("member_monthly_fee", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_table(
        "member_payments",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "member_id",
            sa.BigInteger(),
            sa.ForeignKey("members.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("member_name", sa.String(100), nullable=False),
        sa.Column("card_number", sa.String(32), nullable=False),
        sa.Column("plate_number", sa.String(20), nullable=True),
        sa.Column("vehicle_type_name", sa.String(50), nullable=True),
        sa.Column("receipt_no", sa.String(20), nullable=False, unique=True),
        sa.Column("months", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("payment_method", sa.String(20), nullable=False),
        sa.Column("period_from", sa.Date(), nullable=False),
        sa.Column("period_to", sa.Date(), nullable=False),
        sa.Column("operator_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_void", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_member_payments_member_id", "member_payments", ["member_id"])
    op.create_index("ix_member_payments_created_at", "member_payments", ["created_at"])


def downgrade() -> None:
    op.drop_table("member_payments")
    op.drop_column("vehicle_types", "member_monthly_fee")
