"""Tag lifecycle, participation history and transactional notifications."""
from pathlib import Path

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0004_coordination.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Use a forward correction or verified recovery")
