"""tariff: progressive blocks, fold legacy hourly; worker sessions without a shift

Revision ID: j2k3l4m5n6o7
Revises: i1j2k3l4m5n6
"""

import sqlalchemy as sa
from alembic import op

revision: str = "j2k3l4m5n6o7"
down_revision: str | None = "i1j2k3l4m5n6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "vehicle_types",
        sa.Column("first_block_hours", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column(
        "vehicle_types",
        sa.Column("step_hours", sa.Integer(), server_default="1", nullable=False),
    )
    # "Per jam" = the same rate per started hour = progressive with both rates
    # equal and 1 h blocks, so every existing stay keeps its price.
    op.execute(
        """
        UPDATE vehicle_types
        SET base_tariff = COALESCE(NULLIF(hourly_rate, 0), base_tariff),
            hourly_rate = COALESCE(NULLIF(hourly_rate, 0), base_tariff),
            tariff_mode = 'progressive'
        WHERE tariff_mode = 'hourly'
        """
    )
    # POS check-in works without a master shift (Romi, 2026-12-03).
    op.alter_column("worker_sessions", "shift_id", existing_type=sa.BigInteger(), nullable=True)


def downgrade() -> None:
    op.alter_column("worker_sessions", "shift_id", existing_type=sa.BigInteger(), nullable=False)
    op.drop_column("vehicle_types", "step_hours")
    op.drop_column("vehicle_types", "first_block_hours")
