"""Scoped events, registrations, allocations and tasks."""

from pathlib import Path

from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0009_events_tasks.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Use a forward correction or verified recovery")
