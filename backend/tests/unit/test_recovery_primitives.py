import base64
import os
from uuid import uuid4

import pytest
from cryptography.exceptions import InvalidTag
from pydantic import ValidationError

from yrc.core.config import Settings
from yrc.modules.audit.service import safe_metadata
from yrc.modules.backups import crypto
from yrc.modules.backups.contracts import BackupRequest, RestoreDecision, RestoreRequest
from yrc.modules.backups.pgtools import BackupFailure, PgStagingRestore, schema_name
from yrc.modules.backups.storage import LocalBackupStorage
from yrc.modules.backups.worker import configured_runtime


def test_streaming_backup_encryption_roundtrip_and_private_permissions(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(os.urandom(crypto.CHUNK + 31))
    key = os.urandom(32)
    first, second = tmp_path / "first", tmp_path / "second"
    sha, size = crypto.encrypt_file(source, first, key)
    crypto.encrypt_file(source, second, key)
    assert sha == crypto.digest(first)[0] and size == source.stat().st_size + 36
    assert first.read_bytes() != second.read_bytes()
    out = tmp_path / "decrypted"
    crypto.decrypt_file(first, out, key)
    assert source.read_bytes() == out.read_bytes()
    assert first.stat().st_mode & 0o777 == out.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        crypto.encrypt_file(source, first, key)
    assert crypto.key_bytes(base64.urlsafe_b64encode(key)) == key


@pytest.mark.parametrize("fault", ["key", "header", "body", "tag", "truncated"])
def test_backup_authentication_failure_never_returns_plaintext(tmp_path, fault):
    source, encrypted, out = (tmp_path / name for name in ("source", "encrypted", "out"))
    source.write_bytes(b"synthetic private backup" * 100)
    key = os.urandom(32)
    crypto.encrypt_file(source, encrypted, key)
    data = bytearray(encrypted.read_bytes())
    if fault == "key":
        key = os.urandom(32)
    elif fault == "truncated":
        data = data[:12]
    else:
        data[{"header": 0, "body": 30, "tag": -1}[fault]] ^= 1
    encrypted.write_bytes(data)
    with pytest.raises((ValueError, InvalidTag)):
        crypto.decrypt_file(encrypted, out, key)
    assert not out.exists()


def test_recovery_contracts_never_accept_commands_paths_or_actor_spoofing():
    key = str(uuid4())
    for extra in ({"database_url": "synthetic"}, {"command": "touch x"}, {"actor_id": key}):
        with pytest.raises(ValidationError):
            BackupRequest(idempotency_key=key, **extra)
    with pytest.raises(ValidationError):
        RestoreRequest(idempotency_key=key, backup_run_id=key, reason="        ")
    with pytest.raises(ValidationError):
        RestoreDecision(decision="APPROVE", version=1, reason="short")
    with pytest.raises(BackupFailure, match="UNSAFE_TARGET"):
        PgStagingRestore(
            "postgresql+psycopg://a@localhost/source", "postgresql+psycopg://b@other/source"
        )
    with pytest.raises(BackupFailure):
        schema_name("public;DROP TABLE users")
    assert str(BackupFailure("sensitive arbitrary error")) == "OPERATION_FAILED"


def test_settings_representations_hide_database_and_backup_secrets():
    settings = Settings(
        database_url="postgresql+psycopg://u:synthetic-secret@localhost/test",
        backup_source_database_url="postgresql+psycopg://u:source-secret@host/test",
        backup_encryption_key="key-secret",
    )
    assert "synthetic-secret" not in repr(settings)
    assert "source-secret" not in repr(settings) and "key-secret" not in repr(settings)
    assert configured_runtime(settings.model_copy(update={"backup_enabled": False})) is None


def test_audit_projection_discards_arbitrary_personal_fields_and_nested_values():
    value = safe_metadata(
        {
            "phone": "private",
            "email": "private",
            "reason": "private",
            "status": {"unexpected": "dict"},
            "version": 2,
            "fields": ["phone", "private name"],
            "permissions": ["reports.view", "x"],
        },
        {"reports.view"},
    )
    assert value == {"version": 2, "fields": ["phone"], "permissions": ["reports.view"]}


def test_backup_store_is_private_bounded_and_non_overwriting(tmp_path):
    store = LocalBackupStorage(str(tmp_path / "private"))
    source = tmp_path / "source"
    source.write_bytes(b"synthetic")
    key = "a" * 64
    store.put_file(key, source)
    assert (store.root / key).stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        store.put_file(key, source)
    with pytest.raises(ValueError):
        store.get_file(key, tmp_path / "bounded", 1)
    assert not (tmp_path / "bounded").exists()
    with pytest.raises(ValueError):
        store.get_file("../unsafe", tmp_path / "unsafe", 100)


def test_database_engine_preserves_scoped_options_and_statement_timeout(monkeypatch):
    from yrc.core import db

    settings = Settings(
        database_url="postgresql+psycopg://u@localhost/test?options=-csearch_path%3Dsynthetic"
    )
    captured = {}

    def build(url, **kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(db, "get_settings", lambda: settings)
    monkeypatch.setattr(db, "create_engine", build)
    db.get_engine.cache_clear()
    try:
        db.get_engine()
        assert "-csearch_path=synthetic" in captured["connect_args"]["options"]
        assert "statement_timeout=15000" in captured["connect_args"]["options"]
    finally:
        db.get_engine.cache_clear()
