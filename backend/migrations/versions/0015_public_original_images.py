"""Preserve direct JPEG/PNG image bytes;retain applied0014 unchanged."""

from pathlib import Path

from alembic import op

revision = "0015"
down_revision = "0014"


def upgrade():
    sql = (Path(__file__).parents[1] / "sql" / "0015_public_original_images.sql").read_text()
    op.get_bind().connection.driver_connection.execute(sql, prepare=False)


def downgrade():
    raise RuntimeError("Use a forward correction or authorized recovery")
