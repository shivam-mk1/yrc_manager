"""Private streaming adapters;API responses never contain these paths/keys."""

import hashlib
import os
import tempfile
from pathlib import Path

from yrc.modules.files.storage import LocalStorage, S3Storage, validate_key

CHUNK = 1024 * 1024


class LocalBackupStorage:
    backend = "local"

    def __init__(self, root):
        self.files = LocalStorage(root)
        self.root = self.files.root
        self.namespace = hashlib.sha256(("local:" + str(self.root)).encode()).hexdigest()

    def put_file(self, key, source):
        validate_key(key)
        fd, temporary = tempfile.mkstemp(prefix=".backup-", dir=self.root)
        try:
            with os.fdopen(fd, "wb") as output, Path(source).open("rb") as data:
                for chunk in iter(lambda: data.read(CHUNK), b""):
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            os.link(temporary, self.root / key, follow_symlinks=False)
            directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            os.unlink(temporary)

    def get_file(self, key, target, maximum):
        validate_key(key)
        fd = os.open(self.root / key, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            with os.fdopen(fd, "rb") as source:
                out = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                self._copy_bounded(source, out, maximum)
        except FileExistsError:
            raise
        except Exception:
            Path(target).unlink(missing_ok=True)
            raise

    @staticmethod
    def _copy_bounded(source, out, maximum):
        size = 0
        with os.fdopen(out, "wb") as output:
            for chunk in iter(lambda: source.read(CHUNK), b""):
                size += len(chunk)
                if size > maximum:
                    raise ValueError("Backup size limit exceeded")
                output.write(chunk)

    def delete(self, key):
        self.files.delete(key)


class S3BackupStorage:
    backend = "s3"

    def __init__(self, settings):
        configured = settings.model_copy(
            update={
                "s3_bucket": settings.backup_s3_bucket,
                "s3_endpoint": settings.backup_s3_endpoint,
                "s3_region": settings.backup_s3_region,
            }
        )
        private = S3Storage(configured)
        self.client, self.bucket = private.client, private.bucket
        self.namespace = hashlib.sha256(
            (
                "s3:"
                + str(settings.backup_s3_endpoint)
                + ":"
                + str(settings.backup_s3_region)
                + ":"
                + self.bucket
            ).encode()
        ).hexdigest()

    def put_file(self, key, source):
        validate_key(key)
        with Path(source).open("rb") as data:
            self.client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=data,
                ContentLength=Path(source).stat().st_size,
                ContentType="application/octet-stream",
                ServerSideEncryption="AES256",
                IfNoneMatch="*",
            )

    def get_file(self, key, target, maximum):
        validate_key(key)
        body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
        size = 0
        created = False
        try:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            created = True
            with os.fdopen(fd, "wb") as output:
                while data := body.read(CHUNK):
                    size += len(data)
                    if size > maximum:
                        raise ValueError("Backup size limit exceeded")
                    output.write(data)
        except Exception:
            if created:
                Path(target).unlink(missing_ok=True)
            raise
        finally:
            body.close()

    def delete(self, key):
        validate_key(key)
        self.client.delete_object(Bucket=self.bucket, Key=key)
