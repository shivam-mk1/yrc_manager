from uuid import UUID

from sqlalchemy import Connection, text

from yrc.core.errors import ServiceError
from yrc.modules.donors.contracts import DonorIdentity, normalized_phone

DONOR_SELECT = """
 SELECT dp.*,to_jsonb(img)->>'secure_url' AS image_url,
    p.full_name,p.email,p.phone,p.is_student,p.roll_number,u.id AS member_user_id,
    latest.donation_date AS last_donation_date,latest.interval_months_applied AS applied_months,
    latest.interval_category_snapshot AS applied_category,
    configured.interval_months AS configured_interval_months
 FROM donor_profiles dp JOIN people p ON p.id=dp.person_id
 LEFT JOIN users u ON u.person_id=p.id
 LEFT JOIN file_assets img ON img.id=CAST(to_jsonb(dp)->>'image_file_id' AS uuid)
 LEFT JOIN donation_interval_rules configured ON configured.interval_category=dp.interval_category
    AND configured.is_active
 LEFT JOIN LATERAL (SELECT donation_date,interval_months_applied,interval_category_snapshot
    FROM donations WHERE donor_profile_id=dp.id
    ORDER BY donation_date DESC,created_at DESC,id DESC LIMIT 1) latest ON TRUE
"""


def get_donor(conn: Connection, donor_id: UUID, lock: bool = False):
    row = (
        conn.execute(
            text(DONOR_SELECT + " WHERE dp.id=:id" + (" FOR UPDATE OF dp,p" if lock else "")),
            {"id": donor_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ServiceError(404, "Donor not found")
    return row


def identity_matches(row, data: DonorIdentity) -> bool:
    return (
        row["full_name"].strip().casefold() == data.full_name.casefold()
        and row["email"].strip().lower() == str(data.email)
        and normalized_phone(row["phone"]).lstrip("+") == data.phone.lstrip("+")
        and row["is_student"] == data.is_student
        and (row["roll_number"] or None) == data.roll_number
    )


def lock_identity(conn: Connection, data: DonorIdentity) -> None:
    identity_lock(conn)
    keys = [f"email:{data.email}", f"phone:{data.phone.lstrip('+')}"]
    if data.roll_number:
        keys.append(f"roll:{data.roll_number}")
    for key in sorted(keys):
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), {"key": key})


def identity_lock(conn: Connection) -> None:
    # Small organization registry: serialize identity writes before any person/profile lock.
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('yrc.identity.registry',0))"))


def candidates(conn: Connection, data: DonorIdentity):
    return (
        conn.execute(
            text("""
        SELECT * FROM people WHERE LOWER(BTRIM(email))=:email
            OR regexp_replace(phone,'[^0-9]','','g')=:phone
            OR (CAST(:roll AS text) IS NOT NULL AND is_student AND roll_number=:roll)
        ORDER BY id FOR UPDATE
    """),
            {"email": str(data.email), "phone": data.phone.lstrip("+"), "roll": data.roll_number},
        )
        .mappings()
        .all()
    )


def resolve_person(conn: Connection, data: DonorIdentity, person_id: UUID | None) -> UUID:
    lock_identity(conn, data)
    existing = candidates(conn, data)
    if person_id is not None:
        person = (
            conn.execute(text("SELECT * FROM people WHERE id=:id FOR UPDATE"), {"id": person_id})
            .mappings()
            .first()
        )
        if person is None or not identity_matches(person, data):
            raise ServiceError(409, "Explicit person identity does not match")
        if any(row["id"] != person_id for row in existing):
            raise ServiceError(409, "Ambiguous contact identity requires reconciliation")
        return person_id
    if existing:
        raise ServiceError(409, "Existing contact identity requires an explicit matching reference")
    return conn.execute(
        text("""
        INSERT INTO people(full_name,email,phone,is_student,roll_number)
        VALUES (:full_name,:email,:phone,:is_student,:roll_number) RETURNING id
    """),
        data.model_dump(),
    ).scalar_one()


def resolve_profile(
    conn: Connection,
    data: DonorIdentity,
    person_id: UUID | None,
    donor_id: UUID | None,
    domain_id: UUID,
    actor_id: UUID,
):
    lock_identity(conn, data)
    if donor_id:
        row = get_donor(conn, donor_id, lock=True)
        if (
            not identity_matches(row, data)
            or row["blood_group"] != data.blood_group
            or row["interval_category"] != data.interval_category
            or not row["is_active"]
        ):
            raise ServiceError(404, "Donor not found")
        if person_id and person_id != row["person_id"]:
            raise ServiceError(409, "Donor/person mismatch")
        return row
    person_id = resolve_person(conn, data, person_id)
    existing = conn.execute(
        text("SELECT id FROM donor_profiles WHERE person_id=:person"), {"person": person_id}
    ).scalar_one_or_none()
    if existing:
        return resolve_profile(conn, data, person_id, existing, domain_id, actor_id)
    donor_id = conn.execute(
        text("""
        INSERT INTO donor_profiles(person_id,blood_group,interval_category,
            domain_id,created_by_user_id)
        VALUES (:person,:group,:category,:domain,:actor) RETURNING id
    """),
        {
            "person": person_id,
            "group": data.blood_group,
            "category": data.interval_category,
            "domain": domain_id,
            "actor": actor_id,
        },
    ).scalar_one()
    return get_donor(conn, donor_id)
