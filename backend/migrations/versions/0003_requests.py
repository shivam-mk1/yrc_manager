"""Verified private requisitions and durable OCR processing."""
from pathlib import Path

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0003_requests.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Use a forward correction or verified recovery")
