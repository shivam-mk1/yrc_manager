"""Scoped audit and durable encrypted backup/recovery operations."""

from pathlib import Path

from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0013_operations_recovery.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Use a forward correction or verified recovery")
