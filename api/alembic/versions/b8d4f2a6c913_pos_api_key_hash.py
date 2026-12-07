"""pos: per-booth API key hash

Revision ID: b8d4f2a6c913
Revises: a7c3e91f5b20
"""

import sqlalchemy as sa
from alembic import op

revision: str = "b8d4f2a6c913"
down_revision: str | None = "a7c3e91f5b20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("pos", sa.Column("api_key_hash", sa.String(64), nullable=True))
    op.create_unique_constraint("pos_api_key_hash_key", "pos", ["api_key_hash"])


def downgrade() -> None:
    op.drop_constraint("pos_api_key_hash_key", "pos", type_="unique")
    op.drop_column("pos", "api_key_hash")
