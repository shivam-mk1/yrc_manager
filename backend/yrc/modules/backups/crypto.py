"""Streaming AES256-GCM;decrypted files are unusable until authentication succeeds."""

import base64
import hashlib
import os
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

MAGIC = b"YRCBKP1\0"
CHUNK = 1024 * 1024


def key_bytes(encoded):
    try:
        key = base64.b64decode(encoded, altchars=b"-_", validate=True)
    except Exception as exc:
        raise ValueError("Invalid backup encryption key") from exc
    if len(key) != 32:
        raise ValueError("AES256 requires a 32-byte key")
    return key


def digest(path):
    result = hashlib.sha256()
    size = 0
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(CHUNK), b""):
            result.update(chunk)
            size += len(chunk)
    return result.hexdigest(), size


def encrypt_file(source, target, key):
    if len(key) != 32:
        raise ValueError("AES256 requires a 32-byte key")
    header = MAGIC + os.urandom(12)
    encryptor = Cipher(algorithms.AES(key), modes.GCM(header[8:])).encryptor()
    encryptor.authenticate_additional_data(header)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as output, Path(source).open("rb") as plain:
            output.write(header)
            for chunk in iter(lambda: plain.read(CHUNK), b""):
                output.write(encryptor.update(chunk))
            output.write(encryptor.finalize())
            output.write(encryptor.tag)
            output.flush()
            os.fsync(output.fileno())
    except Exception:
        Path(target).unlink(missing_ok=True)
        raise
    return digest(target)


def decrypt_file(source, target, key):
    if len(key) != 32:
        raise ValueError("AES256 requires a 32-byte key")
    source = Path(source)
    size = source.stat().st_size
    if size < 36:
        raise ValueError("Invalid encrypted backup")
    with source.open("rb") as encrypted:
        header = encrypted.read(20)
        if header[:8] != MAGIC:
            raise ValueError("Invalid encrypted backup header")
        encrypted.seek(-16, 2)
        tag = encrypted.read(16)
        encrypted.seek(20)
        decryptor = Cipher(algorithms.AES(key), modes.GCM(header[8:], tag)).decryptor()
        decryptor.authenticate_additional_data(header)
        remaining = size - 36
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as output:
                while remaining:
                    data = encrypted.read(min(CHUNK, remaining))
                    if not data:
                        raise ValueError("Truncated encrypted backup")
                    remaining -= len(data)
                    output.write(decryptor.update(data))
                # Never pg_restore/open returned plaintext before this verifies the tag.
                output.write(decryptor.finalize())
                output.flush()
                os.fsync(output.fileno())
        except Exception:
            Path(target).unlink(missing_ok=True)
            raise
    return target
