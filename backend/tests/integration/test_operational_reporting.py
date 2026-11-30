import json
import os
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from donation_support import auth, completed, make_request, scalar
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from yrc.core.config import get_settings
from yrc.modules.files.reconcile import inventory

pytestmark = pytest.mark.integration


def interval(**changes):
    now = datetime.now(UTC)
    return {
        "starts_at": (now - timedelta(days=3)).isoformat(),
        "ends_at": (now + timedelta(days=3)).isoformat(),
        **changes,
    }


def test_reports_aggregate_actual_completed_donations_not_matches_or_tags(api):
    request = make_request(api)
    completed(api)
    volunteer = str(api["accounts"]["Volunteer"]["id"])
    response = api["client"].post(
        f"/api/v1/requests/{request['id']}/tags",
        headers=auth(api, "Domain Lead"),
        json={"volunteer_user_id": volunteer},
    )
    assert response.status_code in (200, 201), response.text
    response = api["client"].get(
        "/api/v1/reports/overview",
        headers=auth(api, "Domain Lead"),
        params=interval(domain_id=api["domain_id"]),
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["metrics"]["requests"] == {"OPEN": 1}
    assert result["metrics"]["donations"] == {"SELF": 1}
    assert result["metrics"]["goodies"] == {"PENDING": 1}
    assert result["metrics"]["matches"] == {}
    assert str(result["donated_units"]) in ("1", "1.0", "1.00")
    assert "SENSITIVE SYNTHETIC PATIENT" not in response.text and "9876543210" not in response.text
    response = api["client"].get(
        "/api/v1/reports/volunteer-contributions",
        headers=auth(api, "Domain Lead"),
        params=interval(domain_id=api["domain_id"]),
    )
    assert response.status_code == 200, response.text
    own = next(row for row in response.json()["items"] if row["user_id"] == volunteer)
    assert own["self_donations"] == 1 and own["request_participations"] == 0


def test_report_domain_scope_permission_and_date_validation(api):
    with api["engine"].begin() as conn:
        other = conn.execute(
            text("INSERT INTO domains(name) VALUES ('Other report domain') RETURNING id")
        ).scalar_one()
    path = "/api/v1/reports/overview"
    assert api["client"].get(path, headers=auth(api), params=interval()).status_code == 403
    assert (
        api["client"].get(path, headers=auth(api, "Domain Lead"), params=interval()).status_code
        == 403
    )
    assert (
        api["client"]
        .get(path, headers=auth(api, "Domain Lead"), params=interval(domain_id=str(other)))
        .status_code
        == 404
    )
    assert (
        api["client"].get(path, headers=auth(api, "Coordinator"), params=interval()).status_code
        == 200
    )
    assert api["client"].get(path, headers=auth(api, "Coordinator"), params={}).status_code == 422
    assert (
        api["client"]
        .get(
            path,
            headers=auth(api, "Coordinator"),
            params=interval(starts_at="2020-01-01T00:00:00Z"),
        )
        .status_code
        == 422
    )
    assert (
        api["client"]
        .get(
            path, headers=auth(api, "Coordinator"), params=interval(starts_at="2026-01-01T00:00:00")
        )
        .status_code
        == 422
    )
    assert (
        api["client"]
        .get(
            path, headers=auth(api, "Coordinator"), params=interval(ends_at="2020-01-01T00:00:00Z")
        )
        .status_code
        == 422
    )


def test_bounded_csv_report_has_safe_columns_and_audits_export(api, monkeypatch):
    completed(api)
    make_request(api)
    response = api["client"].get(
        "/api/v1/reports/export", headers=auth(api, "Coordinator"), params=interval()
    )
    assert response.status_code == 200, response.text
    assert response.text.startswith("source,id,occurred_at,state")
    assert (
        "SENSITIVE" not in response.text
        and "phone" not in response.text
        and "@" not in response.text
    )
    assert scalar(api, "SELECT COUNT(*) FROM audit_logs WHERE action='reports.export'") == 1
    from yrc.modules.reports import service

    monkeypatch.setattr(
        service,
        "get_settings",
        lambda: get_settings().model_copy(update={"report_export_limit": 1}),
    )
    response = api["client"].get(
        "/api/v1/reports/export", headers=auth(api, "Coordinator"), params=interval()
    )
    assert response.status_code == 413
    assert scalar(api, "SELECT COUNT(*) FROM audit_logs WHERE action='reports.export'") == 1


def test_audit_scopes_filters_cursor_and_safe_projection(api):
    completed(api)
    headers = auth(api, "Super Admin")
    response = api["client"].get(
        "/api/v1/audit", headers=headers, params={"action": "donation.create", "limit": 1}
    )
    assert response.status_code == 200, response.text
    first = response.json()["items"][0]
    assert first["domain_id"] == api["domain_id"]
    response = api["client"].get(
        "/api/v1/audit",
        headers=headers,
        params={"action": "donation.create", "before_id": first["id"]},
    )
    assert response.json()["items"] == []
    response = api["client"].get(
        "/api/v1/audit",
        headers=headers,
        params={
            "actor_id": str(api["accounts"]["Volunteer"]["id"]),
            "entity_type": "donation",
            "entity_id": first["entity_id"],
            **interval(),
        },
    )
    assert response.status_code == 200 and response.json()["items"]
    assert api["client"].get("/api/v1/audit", headers=auth(api)).status_code == 403
    with api["engine"].begin() as conn:
        conn.execute(
            text(
                "INSERT INTO role_permissions(role_id,permission_key) SELECT id,'audit.view' "
                "FROM roles WHERE name='Domain Lead'"
            )
        )
        conn.execute(
            text(
                "INSERT INTO audit_logs(action,entity_type,after_data) "
                "VALUES ('legacy.unknown','unknown',CAST(:data AS jsonb))"
            ),
            {
                "data": json.dumps(
                    {
                        "phone": "SENSITIVE CONTACT",
                        "reason": "SENSITIVE REASON",
                        "version": 2,
                        "status": {"nested": "private"},
                    }
                )
            },
        )
    response = api["client"].get(
        "/api/v1/audit", headers=headers, params={"action": "legacy.unknown"}
    )
    assert response.status_code == 200 and response.json()["items"][0]["after_data"] == {
        "version": 2
    }
    assert "SENSITIVE" not in response.text
    response = api["client"].get("/api/v1/audit", headers=auth(api, "Domain Lead"))
    assert response.status_code == 200
    assert all(row["domain_id"] == api["domain_id"] for row in response.json()["items"])
    assert (
        api["client"]
        .get(
            "/api/v1/audit",
            headers=headers,
            params={"starts_at": "2030-01-01T00:00:00Z", "ends_at": "2020-01-01T00:00:00Z"},
        )
        .status_code
        == 422
    )


def test_orphan_inventory_retains_object_during_uncommitted_database_attachment(api):
    # A real transaction is invisible to the separate inventory connection until commit.
    import hashlib

    key = os.urandom(32).hex()
    content = b"synthetic private file"
    api["storage"].put(key, content, "image/png")
    path = api["storage"].root / key
    os.utime(path, (time.time() - 172800,) * 2)
    with api["engine"].connect() as writer:
        transaction = writer.begin()
        writer.execute(
            text("""INSERT INTO file_assets(id,asset_type,storage_backend,storage_key,
          original_filename,mime_type,size_bytes,sha256,uploaded_by_user_id,
          verified_at) VALUES (:id,'DONATION_PHOTO','local',:key,
          'synthetic.png','image/png',:size,:sha,:user,NOW())"""),
            {
                "id": uuid4(),
                "key": key,
                "size": len(content),
                "sha": hashlib.sha256(content).hexdigest(),
                "user": api["accounts"]["Volunteer"]["id"],
            },
        )
        result = inventory(api["engine"], api["storage"])
        assert result["items"][0]["reason"] == "UNCONFIRMED_ORPHAN"
        assert result["items"][0]["action"] == "RETAIN" and path.read_bytes() == content
        transaction.commit()
    result = inventory(api["engine"], api["storage"])
    assert result["items"][0]["reason"] == "REFERENCED" and path.read_bytes() == content
    assert not result["automatic_deletion_supported"]


def test_private_inventory_never_follows_symlinks_or_prints_unsafe_names(api, tmp_path):
    secret = tmp_path / "outside"
    secret.write_text("private")
    (api["storage"].root / "unsafe-private-name").symlink_to(secret)
    result = inventory(api["engine"], api["storage"], limit=1)
    assert result["items"][0]["reason"] == "UNSAFE_ENTRY"
    assert "unsafe-private-name" not in json.dumps(result)
    assert secret.read_text() == "private"
    with pytest.raises(ValueError):
        inventory(api["engine"], api["storage"], grace_hours=0)


def test_new_audit_records_still_append_only(api):
    completed(api)
    for sql in (
        "UPDATE audit_logs SET action=action",
        "DELETE FROM audit_logs",
        "TRUNCATE audit_logs",
    ):
        with pytest.raises(DBAPIError), api["engine"].begin() as conn:
            conn.execute(text(sql))
