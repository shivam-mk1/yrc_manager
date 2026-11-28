"""Private bytes only; no adapter exposes local paths or public object URLs."""
import os
import re
import tempfile
from pathlib import Path
from typing import Protocol

from yrc.core.config import Settings, get_settings
from yrc.core.errors import ServiceError


class Storage(Protocol):
    backend: str

    def put(self, key: str, data: bytes, mime: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


def validate_key(key: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("Invalid storage key")


class LocalStorage:
    backend = "local"

    def __init__(self, root: str):
        self.root = Path(root).absolute()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.root.lstat()
        if self.root.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Private storage requires an owned, non-symlink 0700 directory")

    def put(self, key: str, data: bytes, mime: str) -> None:
        validate_key(key)
        descriptor, temporary = tempfile.mkstemp(prefix=".upload-", dir=self.root)
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            # Atomic publish without overwriting another object.
            os.link(temporary, self.root / key, follow_symlinks=False)
            directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            os.unlink(temporary)

    def get(self, key: str) -> bytes:
        validate_key(key)
        descriptor = os.open(self.root / key, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as source:
            return source.read(25 * 1024 * 1024 + 1)

    def delete(self, key: str) -> None:
        validate_key(key)
        (self.root / key).unlink(missing_ok=True)


class S3Storage:
    backend = "s3"

    def __init__(self, settings: Settings):
        import boto3
        from botocore.config import Config

        if not settings.s3_bucket:
            raise ValueError("Private S3 bucket is not configured")
        if settings.environment == "production" and settings.s3_endpoint \
                and not settings.s3_endpoint.startswith("https://"):
            raise ValueError("Production S3 endpoint requires HTTPS")
        self.bucket = settings.s3_bucket
        self.client = boto3.client(
            "s3", endpoint_url=settings.s3_endpoint or None, region_name=settings.s3_region,
            config=Config(connect_timeout=5, read_timeout=15, retries={"max_attempts": 2}),
        )
        # Fail closed if privacy cannot be established. Configure compatible bucket support.
        block = self.client.get_public_access_block(Bucket=self.bucket)[
            "PublicAccessBlockConfiguration"
        ]
        if not all(block.get(key) is True for key in (
            "BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets",
        )):
            raise ValueError("Bucket public access must be blocked")

    def put(self, key: str, data: bytes, mime: str) -> None:
        validate_key(key)
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=mime,
                               ServerSideEncryption="AES256")

    def get(self, key: str) -> bytes:
        validate_key(key)
        body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
        try:
            return body.read(25 * 1024 * 1024 + 1)
        finally:
            body.close()

    def delete(self, key: str) -> None:
        validate_key(key)
        self.client.delete_object(Bucket=self.bucket, Key=key)


def get_storage() -> Storage:
    settings = get_settings()
    try:
        if settings.storage_backend == "s3":
            return S3Storage(settings)
        return LocalStorage(settings.private_storage_root)
    except Exception as exc:
        raise ServiceError(503, "Private storage is not configured or unavailable") from exc
