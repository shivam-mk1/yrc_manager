"""Unchanged supplied PostgreSQL schema."""
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0001_reference.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Baseline removal is destructive; restore a verified backup instead")
