"""Operator private inventory. Negative reads never authorize deletion."""

import argparse
import hashlib
import json
import re
import stat
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from yrc.core.config import get_settings
from yrc.core.db import get_engine
from yrc.modules.files.storage import LocalStorage


def inventory(engine, storage, grace_hours=24, limit=1000, now=None):
    if not 1 <= limit <= 10000 or grace_hours < 1:
        raise ValueError("Bounded inventory and positive grace required")
    cutoff = (now or datetime.now(UTC)) - timedelta(hours=grace_hours)
    candidates = []
    if not isinstance(storage, LocalStorage):
        raise ValueError(
            "Automatic S3 listing/deletion is not enabled;use provider inventory runbook"
        )
    for entry in storage.root.iterdir():
        if len(candidates) >= limit:
            break
        info = entry.lstat()
        valid = bool(re.fullmatch(r"[0-9a-f]{64}", entry.name))
        safe_id = entry.name if valid else hashlib.sha256(entry.name.encode()).hexdigest()
        regular = stat.S_ISREG(info.st_mode)
        old = datetime.fromtimestamp(info.st_mtime, UTC) < cutoff
        with engine.connect() as conn:
            references = (
                conn.execute(
                    text(
                        "SELECT COUNT(*) FROM file_assets WHERE storage_key=:key "
                        "AND storage_backend='local'"
                    ),
                    {"key": entry.name},
                ).scalar_one()
                if valid and regular
                else 0
            )
        reason = (
            "UNSAFE_ENTRY"
            if not regular or not valid
            else "REFERENCED"
            if references
            else "RECENT"
            if not old
            else "UNCONFIRMED_ORPHAN"
        )
        candidates.append(
            {"object_id": safe_id, "size_bytes": info.st_size, "reason": reason, "action": "RETAIN"}
        )
    # No delete method:even an old object with zero visible references may still commit.
    return {
        "dry_run": True,
        "automatic_deletion_supported": False,
        "items": candidates,
        "limit": limit,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grace-hours", type=int, default=24)
    parser.add_argument("--limit", type=int, default=1000)
    args = parser.parse_args()
    settings = get_settings()
    if settings.storage_backend != "local":
        raise SystemExit(
            "Use private provider inventory and the operator write-fence runbook;"
            "no deletion performed"
        )
    result = inventory(
        get_engine(), LocalStorage(settings.private_storage_root), args.grace_hours, args.limit
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
