"""Donor management, matching, immutable donations and goodies history."""
from pathlib import Path

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0005_donors_donations.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Use a forward correction or verified recovery")
