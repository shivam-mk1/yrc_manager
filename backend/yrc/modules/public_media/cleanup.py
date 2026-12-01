"""Bounded retries for committed donor-image retirements;never scan/delete unknown orphans."""

import argparse
import json

from sqlalchemy import text

from yrc.core.db import get_engine
from yrc.modules.public_media.donor_images import process_deletion
from yrc.modules.public_media.provider import get_public_media


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Execute known committed retirements")
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    if not 1 <= args.limit <= 25:
        parser.error("Use a bounded limit1..25")
    engine = get_engine()
    with engine.connect() as conn:
        pending = conn.execute(
            text("SELECT COUNT(*) FROM public_media_deletions WHERE status='PENDING'")
        ).scalar_one()
    processed = 0
    if args.apply:
        provider = get_public_media()
        if provider is None:
            raise SystemExit("Public provider disabled;no deletion performed")
        for _ in range(args.limit):
            if not process_deletion(engine, provider):
                break
            processed += 1
    print(
        json.dumps(
            {
                "dry_run": not args.apply,
                "pending_before": pending,
                "attempts": processed,
                "unknown_orphan_deletion": False,
            }
        )
    )


if __name__ == "__main__":
    main()
