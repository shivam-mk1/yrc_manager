"""Reject ARRANGED donations of the arranger's own person, preserving history."""
from pathlib import Path

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0006_donation_identity_guard.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Use a forward correction or verified recovery")
