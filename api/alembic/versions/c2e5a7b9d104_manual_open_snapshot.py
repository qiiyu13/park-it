"""manual_open_logs: camera snapshot of each manual open

Revision ID: c2e5a7b9d104
Revises: b8d4f2a6c913
"""

import sqlalchemy as sa
from alembic import op

revision: str = "c2e5a7b9d104"
down_revision: str | None = "b8d4f2a6c913"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SET NULL: snapshot retention / disk cleanup may delete the photo; the
    # manual-open record itself must stay.
    op.add_column(
        "manual_open_logs",
        sa.Column(
            "snapshot_id",
            sa.BigInteger(),
            sa.ForeignKey("snapshots.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("manual_open_logs", "snapshot_id")
