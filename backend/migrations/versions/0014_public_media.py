"""Normalized public requisition pages and donor profile images."""

from pathlib import Path

from alembic import op

revision = "0014"
down_revision = "0013"


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0014_public_media.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Forward-only migration;restore through the authorized recovery workflow")
