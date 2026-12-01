import pytest
from sqlalchemy import create_engine, text
from test_recovery_operations import runtime as runtime  # Explicit fixture re-export.

from yrc.core.db import SCHEMA_REVISION
from yrc.modules.backups.pgtools import BackupFailure

pytestmark = pytest.mark.integration


def test_real_pg_tools_restore_missing_schema_and_refuse_existing_data(api, runtime, tmp_path):
    archive = tmp_path / "source.dump"
    revision, schema = runtime.dumper.dump(archive)
    result = runtime.restorer.stage(archive, expected_revision=revision)
    assert result.revision == SCHEMA_REVISION
    assert result.health == {"live": 200, "ready": 200, "unauthenticated": 401}
    with pytest.raises(BackupFailure, match="STAGING_NOT_EMPTY"):
        runtime.restorer.stage(archive, expected_revision=revision)
    engine = create_engine(
        runtime.restorer.target_url, connect_args={"options": "-csearch_path=" + schema}
    )
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM users")).scalar_one() == 5
    finally:
        engine.dispose()
