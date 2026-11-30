"""Transactional push outbox, leases and private device registration."""
from pathlib import Path

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0007_notification_delivery.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Use a forward correction or verified recovery")
