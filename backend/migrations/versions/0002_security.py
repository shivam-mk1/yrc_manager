"""Authentication, domain scaffolding and explicit permission hardening."""
from pathlib import Path

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0002_security.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Security migrations require forward correction or verified recovery")
