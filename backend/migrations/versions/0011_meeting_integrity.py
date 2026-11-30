"""Forward correction for meeting identity and history invariants."""

from pathlib import Path

from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0011_meeting_integrity.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Use a forward correction or verified recovery")
