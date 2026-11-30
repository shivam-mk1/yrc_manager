from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from donation_support import auth, make_request, scalar

pytestmark = pytest.mark.integration


class TestPush:
    __test__ = False
    enabled = True
    disabled_code = ""

    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail

    def send(self, token, payload):
        from yrc.modules.notifications.providers import PushFailure

        self.calls.append((token, payload))
        if self.fail:
            raise PushFailure(self.fail)


def device(api, role="Volunteer", token=None):
    token = token or "synthetic-device-" + uuid4().hex
    response = api["client"].post(
        "/api/v1/devices", headers=auth(api, role), json={"token": token, "platform": "ANDROID"}
    )
    assert response.status_code == 201, response.text
    return response.json(), token


def event(api, key=None):
    from yrc.modules.notifications.emitter import emit

    with api["engine"].begin() as conn:
        return emit(
            conn,
            api["accounts"]["Volunteer"]["id"],
            "TASK_ASSIGNED",
            api["accounts"]["Volunteer"]["id"],
            key or uuid4().hex,
        )


def due(api):
    from sqlalchemy import text

    with api["engine"].begin() as conn:
        conn.execute(
            text(
                "UPDATE notification_outbox SET next_attempt_at=NOW()-INTERVAL '1 second' "
                "WHERE status IN ('RETRY','DISABLED')"
            )
        )


def settings():
    from yrc.core.config import get_settings

    return get_settings()


def test_outbox_transaction_atomicity_idempotency_and_content(api):
    from yrc.modules.notifications.emitter import emit

    target = api["accounts"]["Volunteer"]["id"]
    key = uuid4().hex
    with pytest.raises(RuntimeError), api["engine"].begin() as conn:
        emit(conn, target, "TASK_ASSIGNED", target, key)
        assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 0
        raise RuntimeError("Synthetic rollback")
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 0
    first = event(api, key)
    assert event(api, key) == first
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 1
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 1
    row = api["client"].get("/api/v1/notifications", headers=auth(api)).json()["items"][0]
    assert row["body"] == "A task assignment is available."


def test_tag_notification_automatically_enqueues_in_same_transaction(api):
    request = make_request(api)
    response = api["client"].post(
        f"/api/v1/requests/{request['id']}/tags",
        headers=auth(api, "Domain Lead"),
        json={
            "volunteer_user_id": str(api["accounts"]["Volunteer"]["id"]),
            "expected_tag_version": 0,
        },
    )
    assert response.status_code == 201
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 1
    assert scalar(api, "SELECT event_type FROM notification_outbox") == "REQUEST_TAGGED"


def test_devices_are_private_owned_idempotent_and_revocable(api):
    first, raw = device(api)
    assert raw not in str(first)
    again, _ = device(api, token=raw)
    assert again["id"] == first["id"]
    other = auth(api, "Coordinator")
    assert api["client"].get("/api/v1/devices", headers=other).json()["items"] == []
    assert api["client"].delete("/api/v1/devices/" + first["id"], headers=other).status_code == 404
    assert (
        api["client"]
        .post("/api/v1/devices", headers=other, json={"token": raw, "platform": "IOS"})
        .status_code
        == 409
    )
    assert (
        api["client"].delete("/api/v1/devices/" + first["id"], headers=auth(api)).status_code == 204
    )
    assert (
        not api["client"].get("/api/v1/devices", headers=auth(api)).json()["items"][0]["is_active"]
    )
    assert scalar(api, "SELECT COUNT(*) FROM device_tokens") == 1
    assert api["client"].get("/api/v1/devices").status_code == 401
    assert api["client"].get("/api/v1/devices?limit=101", headers=auth(api)).status_code == 422


def test_registration_rate_limit_and_capacity(api, monkeypatch):
    monkeypatch.setattr(settings(), "push_max_devices", 1)
    monkeypatch.setattr(settings(), "device_registration_limit", 2)
    device(api)
    headers = auth(api)
    payload = {"token": "synthetic-device-" + uuid4().hex, "platform": "WEB"}
    assert api["client"].post("/api/v1/devices", headers=headers, json=payload).status_code == 409
    assert api["client"].post("/api/v1/devices", headers=headers, json=payload).status_code == 429


def test_disabled_provider_retains_work_without_success_or_attempts(api):
    from yrc.modules.notifications.providers import DisabledPush
    from yrc.modules.notifications.worker import process_one

    event(api)
    assert process_one(api["engine"], DisabledPush(), settings())
    assert scalar(api, "SELECT status FROM notification_outbox") == "DISABLED"
    assert scalar(api, "SELECT attempt_count FROM notification_outbox") == 0
    assert scalar(api, "SELECT push_status FROM notifications") == "NOT_REQUIRED"
    device(api)
    due(api)
    provider = TestPush()
    assert process_one(api["engine"], provider, settings())
    assert scalar(api, "SELECT status FROM notification_outbox") == "DELIVERED"
    assert scalar(api, "SELECT push_status FROM notifications") == "SENT"
    assert len(provider.calls) == 1
    assert not process_one(api["engine"], provider, settings())


def test_concurrent_claims_own_only_one_lease(api):
    from yrc.modules.notifications.delivery import claim

    event(api)
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda _: claim(api["engine"], uuid4(), settings()), range(2)))
    assert sorted(map(len, rows)) == [0, 1]


def test_crash_recovery_and_fenced_completion(api):
    from sqlalchemy import text

    from yrc.modules.notifications.delivery import claim, finish

    event(api)
    first = claim(api["engine"], uuid4(), settings())[0]
    with api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE notification_outbox SET lease_expires_at=NOW()-INTERVAL '1 second'")
        )
    assert not finish(api["engine"], first)
    second = claim(api["engine"], uuid4(), settings())[0]
    assert second.token != first.token and second.attempt == 2
    assert not finish(api["engine"], first)
    assert finish(api["engine"], second)


def test_retry_dead_letter_and_safe_errors(api, monkeypatch):
    from yrc.modules.notifications.worker import process_one

    monkeypatch.setattr(settings(), "push_max_attempts", 2)
    device(api)
    event(api)
    provider = TestPush("DELIVERY_FAILED")
    assert process_one(api["engine"], provider, settings())
    assert scalar(api, "SELECT status FROM notification_outbox") == "RETRY"
    due(api)
    assert process_one(api["engine"], provider, settings())
    assert scalar(api, "SELECT status FROM notification_outbox") == "DEAD"
    assert scalar(api, "SELECT push_status FROM notifications") == "FAILED"
    assert scalar(api, "SELECT last_error_code FROM notification_outbox") == "DELIVERY_FAILED"


def test_invalid_token_deactivation_and_no_device_retention(api):
    from yrc.modules.notifications.worker import process_one

    device(api)
    event(api)
    assert process_one(api["engine"], TestPush("INVALID_TOKEN"), settings())
    assert scalar(api, "SELECT is_active FROM device_tokens") is False
    assert scalar(api, "SELECT status FROM notification_outbox") == "DISABLED"
    assert scalar(api, "SELECT COUNT(*) FROM notification_deliveries") == 1
    new, _ = device(api)
    due(api)
    assert process_one(api["engine"], TestPush(), settings())
    assert scalar(api, "SELECT status FROM notification_outbox") == "DELIVERED"


def test_expired_last_attempt_is_dead_lettered(api, monkeypatch):
    from sqlalchemy import text

    from yrc.modules.notifications.delivery import claim

    monkeypatch.setattr(settings(), "push_max_attempts", 1)
    event(api)
    claim(api["engine"], uuid4(), settings())
    with api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE notification_outbox SET lease_expires_at=NOW()-INTERVAL '1 second'")
        )
    assert claim(api["engine"], uuid4(), settings()) == []
    assert scalar(api, "SELECT status FROM notification_outbox") == "DEAD"


def test_health_and_openapi_contract(api):
    assert (
        api["client"].get("/api/v1/notifications/delivery-health", headers=auth(api)).status_code
        == 403
    )
    response = api["client"].get(
        "/api/v1/notifications/delivery-health", headers=auth(api, "Super Admin")
    )
    assert response.status_code == 200 and set(response.json()) == {"states", "oldest_due_at"}
    schema = api["client"].get("/api/openapi.json").json()
    assert "/api/v1/devices" in schema["paths"]
    fields = schema["components"]["schemas"]["Device"]["properties"]
    assert "token" not in fields and "token_hash" not in fields
    assert schema["components"]["schemas"]["DeviceRegister"]["properties"]["token"]["writeOnly"]


def test_partial_success_is_not_resent_on_retry(api):
    from yrc.modules.notifications.providers import PushFailure
    from yrc.modules.notifications.worker import process_one

    device(api)
    device(api)
    event(api)

    class Partial(TestPush):
        def send(self, token, payload):
            self.calls.append((token, payload))
            if len(self.calls) == 2:
                raise PushFailure("DELIVERY_FAILED")

    provider = Partial()
    assert process_one(api["engine"], provider, settings())
    assert scalar(api, "SELECT COUNT(*) FROM notification_deliveries") == 1
    due(api)
    assert process_one(api["engine"], provider, settings())
    assert len(provider.calls) == 3
    assert provider.calls[0][0] != provider.calls[2][0]
    assert scalar(api, "SELECT status FROM notification_outbox") == "DELIVERED"


def test_stale_invalid_ack_does_not_revoke_reregistered_device(api):
    from yrc.modules.notifications.delivery import acknowledge, claim, targets

    _, raw = device(api)
    event(api)
    lease = claim(api["engine"], uuid4(), settings())[0]
    old = targets(api["engine"], lease, 10)[0]
    device(api, token=raw)
    assert acknowledge(api["engine"], lease, old, True)
    assert scalar(api, "SELECT is_active FROM device_tokens")
    assert len(targets(api["engine"], lease, 10)) == 1


def test_disabled_provider_reaps_exhausted_expired_leases(api, monkeypatch):
    from sqlalchemy import text

    from yrc.modules.notifications.delivery import claim
    from yrc.modules.notifications.providers import DisabledPush
    from yrc.modules.notifications.worker import process_one

    monkeypatch.setattr(settings(), "push_max_attempts", 1)
    event(api)
    claim(api["engine"], uuid4(), settings())
    with api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE notification_outbox SET lease_expires_at=NOW()-INTERVAL '1 second'")
        )
    assert process_one(api["engine"], DisabledPush(), settings())
    assert scalar(api, "SELECT status FROM notification_outbox") == "DEAD"


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE notification_deliveries SET status='INVALID'",
        "DELETE FROM notification_deliveries",
        "TRUNCATE notification_deliveries",
        "UPDATE notification_outbox SET event_type='tampered'",
        "UPDATE device_tokens SET user_id=:other",
    ],
)
def test_delivery_identity_and_history_sql_guards(api, statement):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from yrc.modules.notifications.worker import process_one

    device(api)
    event(api)
    process_one(api["engine"], TestPush(), settings())
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(text(statement), {"other": api["accounts"]["Coordinator"]["id"]})


def test_0006_upgrade_preserves_legacy_inbox_without_replaying(api):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    from yrc.cli import create_member

    schema = "yrc_delivery_upgrade_" + uuid4().hex
    with api["engine"].begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(api["engine"].url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        cfg = Config(str(Path(__file__).parents[2] / "alembic.ini"))
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "0006")
            user = create_member(
                conn,
                name="Synthetic Migration Member",
                email="v@example.org",
                phone="+910000000000",
                role="Volunteer",
                password="test-password",
            )
            old = conn.execute(
                text(
                    "INSERT INTO notifications(recipient_user_id,"
                    "notification_type,title,body) VALUES (:user,'LEGACY',"
                    "'Legacy','Safe legacy message') RETURNING id"
                ),
                {"user": user},
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO device_tokens(user_id,device_token,platform) "
                    "VALUES (:user,'synthetic-legacy-device-token','ANDROID')"
                ),
                {"user": user},
            )
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "0007")
            assert conn.execute(text("SELECT id FROM notifications")).scalar_one() == old
            assert conn.execute(text("SELECT COUNT(*) FROM notification_outbox")).scalar_one() == 0
            assert conn.execute(
                text("SELECT token_hash IS NOT NULL FROM device_tokens")
            ).scalar_one()
    finally:
        engine.dispose()
        with api["engine"].begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
