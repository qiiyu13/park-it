"""worker sessions: at most one open (ACTIVE/PENDING_HANDOVER) session per gate

Revision ID: a7c3e91f5b20
Revises: j2k3l4m5n6o7
"""

from alembic import op

revision: str = "a7c3e91f5b20"
down_revision: str | None = "j2k3l4m5n6o7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing duplicates (two check-ins racing) would make the index fail on
    # production data: keep the newest open session per gate, auto-close the rest.
    op.execute(
        """
        UPDATE worker_sessions ws
        SET status = 'COMPLETED',
            end_type = 'AUTO_CLOSE',
            end_reason = 'duplikat sesi terbuka (migrasi)',
            ended_at = COALESCE(ws.ended_at, now()),
            outgoing_confirmed_at = COALESCE(ws.outgoing_confirmed_at, now())
        FROM (
            SELECT id, ROW_NUMBER() OVER (
                PARTITION BY gate_id ORDER BY started_at DESC, id DESC
            ) AS rn
            FROM worker_sessions
            WHERE status IN ('ACTIVE', 'PENDING_HANDOVER')
        ) dup
        WHERE ws.id = dup.id AND dup.rn > 1
        """
    )
    op.create_index(
        "uq_worker_sessions_gate_open",
        "worker_sessions",
        ["gate_id"],
        unique=True,
        postgresql_where="status IN ('ACTIVE', 'PENDING_HANDOVER')",
    )


def downgrade() -> None:
    op.drop_index("uq_worker_sessions_gate_open", table_name="worker_sessions")
