import hashlib
from contextlib import contextmanager
from uuid import UUID, uuid4

import pytest
from donation_support import auth, completed, image_bytes, reject_audit, scalar

pytestmark = pytest.mark.integration


def upload(api, row, data=None, filename="photo.png", mime="image/png", role="Volunteer"):
    return api["client"].post(f'/api/v1/donations/{row["id"]}/photo',
                              params={"filename": filename},
                              headers={**auth(api, role), "Content-Type": mime},
                              content=image_bytes() if data is None else data)


@pytest.mark.parametrize("format,filename,mime", [("PNG", "photo.png", "image/png"),
                                                ("JPEG", "photo.jpg", "image/jpeg")])
def test_verified_private_photo_without_ocr(api, format, filename, mime):
    row, data = completed(api), image_bytes(format)
    response = upload(api, row, data, filename, mime)
    assert response.status_code == 201, response.text
    assert set(response.json()) == {"photo_file_id"}
    asset = response.json()["photo_file_id"]
    asset_type = scalar(api, "SELECT asset_type FROM file_assets WHERE id=:id", id=asset)
    assert asset_type == "DONATION_PHOTO"
    assert scalar(api, "SELECT COUNT(*) FROM ocr_extractions") == 0
    assert scalar(api, "SELECT sha256 FROM file_assets WHERE id=:id", id=asset) == \
        hashlib.sha256(data).hexdigest()
    assert scalar(api, "SELECT size_bytes FROM file_assets WHERE id=:id", id=asset) == len(data)
    url = f"/api/v1/files/donation-photos/{asset}/content"
    download = api["client"].get(url, headers=auth(api))
    assert download.status_code == 200 and download.content == data
    assert download.headers["Cache-Control"] == "no-store"
    assert "attachment" in download.headers["Content-Disposition"]
    assert upload(api, row).status_code == 409
    assert api["client"].get(url).status_code == 401
    assert scalar(api, "SELECT COUNT(*) FROM audit_logs WHERE action='donation.photo.read'") == 1


@pytest.mark.parametrize("data,filename,mime,expected", [
    (b"not png", "photo.png", "image/png", 422),
    (b"\x89PNG\r\n\x1a\nmalformed", "photo.png", "image/png", 422),
    (b"%PDF-fake", "photo.pdf", "application/pdf", 415),
    (None, "photo.png", "image/jpeg", 415),
    (None, "../photo.png", "image/png", 422),
    (None, "photo.jpg", "image/jpeg", 422),
])
def test_invalid_photo_does_not_store_asset(api, data, filename, mime, expected):
    row = completed(api)
    assert upload(api, row, data, filename, mime).status_code == expected
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0
    assert not list(api["storage"].root.iterdir())


@pytest.mark.parametrize("limit", ["bytes", "pixels", "decompression"])
def test_photo_parser_limits(api, monkeypatch, limit):
    row = completed(api)
    if limit == "bytes":
        from yrc.core.config import get_settings
        monkeypatch.setattr(get_settings(), "upload_max_bytes", 10)
        expected = 413
    elif limit == "pixels":
        from yrc.modules.files import validation
        monkeypatch.setattr(validation, "IMAGE_PIXELS", 10)
        expected = 422
    else:
        from PIL import Image
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)
        expected = 422
    assert upload(api, row).status_code == expected
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0


def test_photo_owner_access_and_request_view_alone_insufficient(api):
    from sqlalchemy import text
    row = completed(api)
    assert upload(api, row, role="Domain Lead").status_code == 404
    asset = upload(api, row).json()["photo_file_id"]
    with api["engine"].begin() as conn:
        conn.execute(text("""
            DELETE FROM role_permissions
            WHERE role_id=(SELECT id FROM roles WHERE name='Coordinator')
              AND permission_key IN ('donor.manage','request.manage')
        """))
    url = f"/api/v1/files/donation-photos/{asset}/content"
    assert api["client"].get(url, headers=auth(api, "Coordinator")).status_code == 404
    assert api["client"].get(url, headers=auth(api, "Domain Lead")).status_code == 200
    assert api["client"].get(f"/api/v1/files/donation-photos/{uuid4()}/content",
                             headers=auth(api)).status_code == 404


@pytest.mark.parametrize("failure", ["missing", "hash", "size"])
def test_missing_or_corrupt_private_photo_fails_closed(api, failure):
    row = completed(api)
    asset = upload(api, row).json()["photo_file_id"]
    key = scalar(api, "SELECT storage_key FROM file_assets WHERE id=:id", id=asset)
    path = api["storage"].root / key
    if failure == "missing":
        path.unlink()
    elif failure == "size":
        path.write_bytes(b"truncated")
    else:
        payload = path.read_bytes()
        path.write_bytes(payload[:-1] + bytes([payload[-1] ^ 1]))
    assert api["client"].get(f"/api/v1/files/donation-photos/{asset}/content",
                             headers=auth(api)).status_code == 503


def test_photo_attachment_db_failure_cleans_only_unreferenced_private_object(api):
    row = completed(api)
    reject_audit(api, "donation.photo.attach")
    assert upload(api, row).status_code == 409
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0
    assert scalar(api, "SELECT photo_file_id FROM donations") is None
    assert not list(api["storage"].root.iterdir())


def test_partial_storage_failure_leaves_no_db_rows(api, monkeypatch):
    row = completed(api)
    original = api["storage"].put

    def fail_after_put(key, data, mime):
        original(key, data, mime)
        raise OSError("Synthetic private storage failure")

    monkeypatch.setattr(api["storage"], "put", fail_after_put)
    assert upload(api, row).status_code == 503
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0
    assert not list(api["storage"].root.iterdir())


class PhotoTransactionFault:
    """Real PostgreSQL transaction, with deterministic commit/rollback ack loss.

    Hold the server-side work open after the application's connection fails so the
    test can complete it later. Ownership reads and verification use separate real
    connections; SQL execution and private storage are never replaced.
    """

    def __init__(self, engine, failure):
        self.engine = engine
        self.failure = failure
        self.connection = engine.connect()
        self.transaction = self.connection.begin()
        self.connects = 0
        self.commit_attempted = False

    @contextmanager
    def connect(self):
        self.connects += 1
        if self.connects == 2:
            yield self
        else:
            with self.engine.connect() as connection:
                yield connection

    def execute(self, *args, **kwargs):
        return self.connection.execute(*args, **kwargs)

    def begin(self):
        return self

    @property
    def is_active(self):
        return self.transaction.is_active

    @property
    def invalidated(self):
        return self.failure == "invalidated" or self.connection.invalidated

    def in_transaction(self):
        return self.connection.in_transaction()

    def commit(self):
        from sqlalchemy.exc import OperationalError
        self.commit_attempted = True
        if self.failure == "after_commit":
            self.transaction.commit()
        raise OperationalError("COMMIT", {}, OSError("Synthetic missing commit acknowledgement"))

    def rollback(self):
        from sqlalchemy.exc import OperationalError
        if self.failure == "after_rollback":
            self.transaction.rollback()
        raise OperationalError(
            "ROLLBACK", {}, OSError("Synthetic missing rollback acknowledgement"),
        )

    def close(self):
        if self.transaction.is_active:
            self.transaction.rollback()
        self.connection.close()


def photo_actor(api):
    from yrc.modules.access.policy import Principal
    return Principal(api["accounts"]["Volunteer"]["id"], uuid4(), "Volunteer",
                     frozenset({"donation.record"}), frozenset({UUID(api["domain_id"])}))


@pytest.mark.parametrize("failure", ["before_visibility", "after_commit"])
def test_uncertain_photo_commit_retains_readable_verified_object(api, failure):
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    from yrc.modules.donations import photos
    row, payload = completed(api), image_bytes()
    fault = PhotoTransactionFault(api["engine"], failure)
    try:
        with pytest.raises(OperationalError):
            photos.attach(fault, api["storage"], photo_actor(api), UUID(row["id"]),
                          payload, "photo.png", "image/png", 10 * 1024 * 1024)
        assert fault.commit_attempted
        objects = list(api["storage"].root.iterdir())
        assert len(objects) == 1 and objects[0].read_bytes() == payload
        # A separate real connection sees no committed asset during the race.
        expected = 0 if failure == "before_visibility" else 1
        assert scalar(api, "SELECT COUNT(*) FROM file_assets") == expected
        assert objects[0].is_file(), "Uncertain visibility must never trigger deletion"
        if failure == "before_visibility":
            fault.transaction.commit()
        with api["engine"].connect() as conn:
            asset = conn.execute(text("""
                SELECT f.* FROM donations d JOIN file_assets f ON f.id=d.photo_file_id
                WHERE d.id=:id
            """), {"id": row["id"]}).mappings().one()
        assert asset["verified_at"] is not None and asset["asset_type"] == "DONATION_PHOTO"
        assert asset["size_bytes"] == len(payload)
        assert asset["sha256"] == hashlib.sha256(payload).hexdigest()
        response = api["client"].get(f'/api/v1/files/donation-photos/{asset["id"]}/content',
                                     headers=auth(api))
        assert response.status_code == 200 and response.content == payload
        assert hashlib.sha256(response.content).hexdigest() == asset["sha256"]
        assert scalar(api, "SELECT COUNT(*) FROM ocr_extractions") == 0
    finally:
        fault.close()


@pytest.mark.parametrize("failure", ["before_rollback", "after_rollback", "invalidated"])
def test_uncertain_photo_rollback_retains_private_orphan(api, failure):
    from sqlalchemy.exc import IntegrityError

    from yrc.modules.donations import photos
    row = completed(api)
    reject_audit(api, "donation.photo.attach")
    fault = PhotoTransactionFault(api["engine"], failure)
    try:
        with pytest.raises(IntegrityError):
            photos.attach(fault, api["storage"], photo_actor(api), UUID(row["id"]),
                          image_bytes(), "photo.png", "image/png", 10 * 1024 * 1024)
        assert not fault.commit_attempted
        assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0
        objects = list(api["storage"].root.iterdir())
        assert len(objects) == 1
        assert objects[0].stat().st_mode & 0o077 == 0
        assert api["storage"].root.stat().st_mode & 0o077 == 0
        assert scalar(api, "SELECT photo_file_id FROM donations") is None
    finally:
        fault.close()
