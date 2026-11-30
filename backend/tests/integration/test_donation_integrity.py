from contextlib import contextmanager

import pytest
from donation_support import completed, create_donor, make_request, match, scalar

pytestmark = pytest.mark.integration


def test_sql_layer_workflow_and_deferred_guards(api):
    from pathlib import Path
    sql = Path(__file__).with_name("phase3c_assertions.sql").read_text()
    with api["engine"].begin() as conn:
        conn.connection.driver_connection.execute(sql, prepare=False)
    assert scalar(api, "SELECT COUNT(*) FROM donations") == 1


@pytest.mark.parametrize("table", ["donations", "donor_profiles", "request_donor_matches"])
def test_historical_entities_cannot_be_hard_deleted(api, table):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    completed(api)
    if table == "request_donor_matches":
        request, (donor, _) = make_request(api), create_donor(api)
        match(api, request, donor)
    assert table in {"donations", "donor_profiles", "request_donor_matches"}
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(text(f"DELETE FROM {table}"))
    assert scalar(api, f"SELECT COUNT(*) FROM {table}") > 0


@pytest.mark.parametrize("table", ["goodies_events", "match_activity"])
@pytest.mark.parametrize("verb", ["UPDATE", "DELETE", "TRUNCATE"])
def test_new_histories_append_only_at_sql_layer(api, table, verb):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    completed(api)
    if table == "match_activity":
        request, (donor, _) = make_request(api), create_donor(api)
        match(api, request, donor)
    assert table in {"goodies_events", "match_activity"}
    statement = {"UPDATE": f"UPDATE {table} SET new_status=new_status",
                 "DELETE": f"DELETE FROM {table}", "TRUNCATE": f"TRUNCATE {table}"}[verb]
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(text(statement))
    assert scalar(api, f"SELECT COUNT(*) FROM {table}") == 1


@pytest.mark.parametrize("column,value", [("donor_name_snapshot", "'tampered'"),
                                         ("donation_date", "DATE '2000-01-01'"),
                                         ("interval_months_applied", "7"),
                                         ("units_donated", "2")])
def test_completed_identity_and_facts_immutable(api, column, value):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    completed(api)
    assert column in {"donor_name_snapshot", "donation_date", "interval_months_applied",
                      "units_donated"}
    with pytest.raises(IntegrityError), api["engine"].begin() as conn:
        conn.execute(text(f"UPDATE donations SET {column}={value}"))


def test_deferred_match_cannot_be_donated_without_donation(api):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    request, (donor, _) = make_request(api), create_donor(api)
    row = match(api, request, donor, "CONFIRMED")
    with pytest.raises(IntegrityError), api["engine"].begin() as conn:
        conn.execute(text("UPDATE request_donor_matches SET match_status='DONATED' WHERE id=:id"),
                     {"id": row["id"]})
    assert scalar(api, "SELECT match_status FROM request_donor_matches") == "CONFIRMED"


def test_goodies_cannot_change_without_transactional_history(api):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    completed(api)
    with pytest.raises(IntegrityError), api["engine"].begin() as conn:
        conn.execute(text("""
            UPDATE donations SET goodies_status='PROVIDED',goodies_provided_at=NOW(),
              goodies_provided_by_user_id=:actor
        """), {"actor": api["accounts"]["Domain Lead"]["id"]})
    assert scalar(api, "SELECT goodies_status FROM donations") == "PENDING"


def test_photo_wrong_asset_type_rejected_at_sql_layer(api):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    row = completed(api)
    request = make_request(api)
    with pytest.raises(IntegrityError), api["engine"].begin() as conn:
        conn.execute(text("UPDATE donations SET photo_file_id=:file WHERE id=:id"),
                     {"file": request["requisition_file_id"], "id": row["id"]})
    assert scalar(api, "SELECT photo_file_id FROM donations") is None


@pytest.mark.parametrize("field,replacement,error", [
    ("self_donor_user_id", ":other", "Self donor identity mismatch"),
    ("recorded_by_user_id", ":other", "Self donor identity mismatch"),
    ("donor_name_snapshot", "'Tampered'", "Donation snapshot must match"),
    ("interval_months_applied", "7", "Active interval rule required"),
    ("donation_date", "CURRENT_DATE+2", "Completed date is in the future"),
    ("domain_id", "NULL", "Active donor and domain required"),
])
def test_direct_sql_insert_cannot_bypass_completion_identity_guards(api, field, replacement, error):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    row = completed(api)
    columns = ["donor_profile_id", "donation_type", "self_donor_user_id", "recorded_by_user_id",
               "donation_date", "domain_id", "donor_name_snapshot", "blood_group_snapshot",
               "email_snapshot", "phone_snapshot", "is_student_snapshot", "roll_number_snapshot",
               "interval_category_snapshot", "interval_months_applied"]
    assert field in columns
    values = [replacement if c == field else c for c in columns]
    with api["engine"].begin() as conn:
        with pytest.raises(IntegrityError) as caught, conn.begin_nested():
            conn.execute(text(f"""
                INSERT INTO donations({','.join(columns)})
                SELECT {','.join(values)} FROM donations WHERE id=:id
            """), {"id": row["id"], "other": api["accounts"]["Domain Lead"]["id"]})
        assert caught.value.orig.sqlstate == "23514"
        assert error in str(caught.value.orig)
    assert scalar(api, "SELECT COUNT(*) FROM donations") == 1


def test_upgrade_0004_preserves_legacy_snapshots_and_unknown_attribution(api):
    from pathlib import Path
    from uuid import uuid4

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    schema = "yrc_legacy3c_" + uuid4().hex
    with api["engine"].begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(api["engine"].url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        cfg = Config(str(Path(__file__).parents[2] / "alembic.ini"))
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "0004")
            conn.connection.driver_connection.execute(
                Path(__file__).with_name("phase3c_legacy.sql").read_text(), prepare=False,
            )
            before = [dict(r) for r in conn.execute(text("SELECT * FROM donations ORDER BY id"))
                      .mappings()]
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
            after = list(conn.execute(text("SELECT * FROM donations ORDER BY id")).mappings())
            for old, new in zip(before, after, strict=True):
                assert all(old[k] == new[k] for k in old)
                assert (new["domain_id"] is not None) == (new["request_id"] is not None)
                assert new["idempotency_key"] is None
            assert conn.execute(text("SELECT domain_id FROM donor_profiles")).scalar_one() is None
            assert conn.execute(text("SELECT created_by_user_id FROM donor_profiles")) \
                .scalar_one() is None
            assert conn.execute(text("SELECT COUNT(*) FROM goodies_events WHERE "
                                     "event_type='LEGACY_SNAPSHOT' AND actor_user_id IS NULL")) \
                .scalar_one() == 2
            assert conn.execute(text("SELECT event_type FROM match_activity")) \
                .scalar_one() == "LEGACY_SNAPSHOT"
    finally:
        engine.dispose()
        with api["engine"].begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def insert_same_person_arranged(conn, source_id):
    from sqlalchemy import text
    # Clone only a synthetic SELF row's validated snapshots; do not use the service
    # so this exercises the independent SQL guard rather than its Python check.
    return conn.execute(text("""
        INSERT INTO donations(donor_profile_id,donation_type,arranged_by_user_id,
            recorded_by_user_id,donation_date,units_donated,domain_id,donor_name_snapshot,
            blood_group_snapshot,email_snapshot,phone_snapshot,is_student_snapshot,
            roll_number_snapshot,interval_category_snapshot,interval_months_applied)
        SELECT donor_profile_id,'ARRANGED',recorded_by_user_id,recorded_by_user_id,
            donation_date,units_donated,domain_id,donor_name_snapshot,blood_group_snapshot,
            email_snapshot,phone_snapshot,is_student_snapshot,roll_number_snapshot,
            interval_category_snapshot,interval_months_applied
        FROM donations WHERE id=:id RETURNING *
    """), {"id": source_id}).mappings().one()


def test_direct_sql_cannot_record_arrangers_own_person(api):
    from sqlalchemy.exc import IntegrityError
    own = completed(api)
    with api["engine"].begin() as conn:
        with pytest.raises(IntegrityError) as caught, conn.begin_nested():
            insert_same_person_arranged(conn, own["id"])
        assert caught.value.orig.sqlstate == "23514"
        assert "ARRANGED donor must differ from arranger" in str(caught.value.orig)
    assert scalar(api, "SELECT COUNT(*) FROM donations") == 1
    assert scalar(api, "SELECT COUNT(*) FROM goodies_events") == 1
    assert scalar(api, "SELECT COUNT(*) FROM audit_logs WHERE action='donation.create'") == 1


@contextmanager
def applied_0005(api):
    from pathlib import Path
    from uuid import uuid4

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    schema = "yrc_v6_upgrade_" + uuid4().hex
    with api["engine"].begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(api["engine"].url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        cfg = Config(str(Path(__file__).parents[2] / "alembic.ini"))
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "0005")
        yield engine, cfg
    finally:
        engine.dispose()
        with api["engine"].begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


@pytest.mark.parametrize("legacy_bad_entry", [False, True])
def test_0006_upgrade_preserves_history_or_refuses_inconsistent_legacy_data(api, legacy_bad_entry):
    from uuid import uuid4

    from alembic import command
    from psycopg.errors import RaiseException
    from sqlalchemy import text

    from yrc.cli import create_member
    from yrc.modules.access.policy import Principal
    from yrc.modules.donations import service
    from yrc.modules.donations.contracts import DonationCreate
    with applied_0005(api) as (engine, cfg):
        with engine.begin() as conn:
            user = create_member(conn, name="Synthetic Upgrade Member", email="upgrade@example.org",
                                 phone="+919999777766", role="Volunteer", password="test-password")
            domain = conn.execute(text("SELECT id FROM domains LIMIT 1")).scalar_one()
        actor = Principal(user, uuid4(), "Volunteer", frozenset({"donation.record"}),
                          frozenset({domain}))
        own = service.create(engine, actor, DonationCreate(
            idempotency_key=uuid4(), donation_type="SELF", donation_date="2024-01-31",
            units_donated=1, domain_id=domain,
            self_profile={"blood_group": "B+", "interval_category": "MALE"},
        ))
        if legacy_bad_entry:
            # Model the actual revision-0005 defect, only in this disposable schema.
            with engine.begin() as conn:
                row = insert_same_person_arranged(conn, own.id)
                service.goodies_event(conn, actor, row)
        else:
            service.create(engine, actor, DonationCreate(
                idempotency_key=uuid4(), donation_type="ARRANGED", donation_date="2024-01-31",
                units_donated=1, domain_id=domain, donor={
                    "full_name": "Synthetic Other Donor", "email": "other.upgrade@example.org",
                    "phone": "+919999777755", "is_student": False,
                    "blood_group": "B+", "interval_category": "UNSPECIFIED",
                },
            ))
        with engine.connect() as conn:
            before = [dict(r) for r in conn.execute(text("SELECT * FROM donations ORDER BY id"))
                      .mappings()]
            triggers = set(conn.execute(text("""
                SELECT tgname FROM pg_trigger WHERE tgrelid='donations'::regclass
            """)).scalars())
        if legacy_bad_entry:
            # Migration wrappers execute via Psycopg directly, so errors are not
            # wrapped in SQLAlchemy's DBAPIError.
            with pytest.raises(RaiseException, match="Reconcile existing same-person ARRANGED") \
                    as caught:
                with engine.begin() as conn:
                    cfg.attributes["connection"] = conn
                    command.upgrade(cfg, "0006")
            assert caught.value.sqlstate == "P0001"
        else:
            with engine.begin() as conn:
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "0006")
        with engine.connect() as conn:
            after = [dict(r) for r in conn.execute(text("SELECT * FROM donations ORDER BY id"))
                     .mappings()]
            assert before == after
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
                "0005" if legacy_bad_entry else "0006")
            after_triggers = set(conn.execute(text("""
                SELECT tgname FROM pg_trigger WHERE tgrelid='donations'::regclass
            """)).scalars())
            assert triggers <= after_triggers
            assert ("arranged_identity_integrity" in after_triggers) != legacy_bad_entry
