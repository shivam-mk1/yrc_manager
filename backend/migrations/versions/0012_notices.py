"""Targeted notices, scheduling, snapshots and acknowledgements."""

from pathlib import Path

from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0012_notices.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Use a forward correction or verified recovery")
