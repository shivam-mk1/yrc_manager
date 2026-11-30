"""Standalone durable delivery: python -m yrc.modules.notifications.worker --once."""

import argparse
import json
import signal
from threading import Event
from uuid import uuid4

from sqlalchemy import text

from yrc.core.config import get_settings
from yrc.core.db import get_engine
from yrc.modules.notices.scheduler import tick as schedule_notices
from yrc.modules.notifications import delivery
from yrc.modules.notifications.providers import PushFailure, get_provider


def process_one(engine, provider, settings, owner=None) -> bool:
    if not provider.enabled:
        return bool(delivery.park_disabled(engine, provider.disabled_code, 25))
    leases = delivery.claim(engine, owner or uuid4(), settings)
    if not leases:
        return False
    lease = leases[0]
    targets = delivery.targets(engine, lease, settings.push_max_devices)
    if targets is None:
        delivery.finish(engine, lease, "RECIPIENT_INACTIVE")
        return True
    error = None
    for device in targets:
        if not delivery.renew(engine, lease, settings.push_lease_seconds):
            return True
        try:
            provider.send(device["device_token"], {"notification_id": str(lease.notification_id)})
        except PushFailure as exc:
            if exc.code == "INVALID_TOKEN":
                if not delivery.acknowledge(engine, lease, device, True):
                    return True
            else:
                error = exc.code
        except Exception:
            error = "DELIVERY_FAILED"
        else:
            if not delivery.acknowledge(engine, lease, device, False):
                return True
    if error is None:
        remaining = delivery.targets(engine, lease, 1)
        if remaining:
            error = "DELIVERY_FAILED"
        elif not delivery.has_success(engine, lease):
            error = "NO_DEVICES"
    delivery.finish(engine, lease, error)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--health", action="store_true", help="Safe worker/database status only")
    args = parser.parse_args()
    settings, engine = get_settings(), get_engine()
    if args.health:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        print(json.dumps({"database": "reachable", "configured_provider": settings.push_provider}))
        return
    provider = get_provider(settings)
    stopping = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    owner = uuid4()
    while not stopping.is_set():
        try:
            scheduled = schedule_notices(engine)
            worked = process_one(engine, provider, settings, owner) or bool(scheduled)
        except Exception:
            # No SDK/DB exception text, tokens, payloads or credentials in worker logs.
            print('{"worker":"retrying","code":"WORKER_UNAVAILABLE"}', flush=True)
            if args.once:
                raise SystemExit(1) from None
            stopping.wait(5)
            continue
        if args.once:
            break
        if not worked:
            stopping.wait(2)


if __name__ == "__main__":
    main()
