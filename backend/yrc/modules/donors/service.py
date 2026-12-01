from uuid import UUID

from sqlalchemy import Engine, text

from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal
from yrc.modules.audit.repository import append_audit
from yrc.modules.donors import repository as repo
from yrc.modules.donors.contracts import (
    DonorCreate,
    DonorDetail,
    DonorPage,
    DonorSummary,
    DonorUpdate,
)
from yrc.modules.donors.intervals import tracking
from yrc.modules.donors.policy import donor_access, manages, require


def summary(row) -> DonorSummary:
    return DonorSummary(
        image_asset_id=row.get("image_file_id"),
        image_url=row.get("image_url"),
        **{
            k: row[k]
            for k in (
                "id",
                "full_name",
                "blood_group",
                "interval_category",
                "is_student",
                "is_active",
                "configured_interval_months",
            )
        },
        **tracking(row["last_donation_date"], row["applied_category"], row["applied_months"]),
    )


def detail(row) -> DonorDetail:
    return DonorDetail(
        **summary(row).model_dump(),
        **{
            k: row[k]
            for k in (
                "person_id",
                "email",
                "phone",
                "roll_number",
                "version",
            )
        },
    )


def directory(
    engine: Engine,
    actor: Principal,
    limit: int,
    offset: int,
    name: str | None,
    group: str | None,
    category: str | None,
    contact: str | None,
) -> DonorPage:
    require(actor, "donor.view")
    if contact:
        require(actor, "donor.manage")
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                repo.DONOR_SELECT
                + """
            WHERE dp.is_active AND (CAST(:name AS text) IS NULL OR p.full_name ILIKE :name)
              AND (CAST(:group AS text) IS NULL OR dp.blood_group=:group)
              AND (CAST(:category AS text) IS NULL OR dp.interval_category=:category)
              AND (CAST(:contact AS text) IS NULL OR (
                (:global OR dp.domain_id=ANY(CAST(:domains AS uuid[])))
                AND (LOWER(p.email)=LOWER(:contact)
                  OR regexp_replace(p.phone,'[^0-9]','','g')=:phone)))
            ORDER BY LOWER(p.full_name),dp.id LIMIT :limit OFFSET :offset
        """
            ),
            {
                "name": f"%{name}%" if name else None,
                "group": group,
                "category": category,
                "contact": contact.strip().lower() if contact else None,
                "phone": ""
                if "@" in (contact or "")
                else "".join(c for c in contact or "" if c.isdigit()),
                "global": manages(actor, None),
                "domains": list(actor.domain_ids),
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
        return DonorPage(items=[summary(r) for r in rows], limit=limit, offset=offset)


def create(engine: Engine, actor: Principal, data: DonorCreate) -> DonorSummary:
    require(actor, "donor.manage")
    if not manages(actor, data.domain_id):
        raise ServiceError(404, "Domain not found")
    with engine.begin() as conn:
        if not conn.execute(
            text("SELECT 1 FROM domains WHERE id=:id AND is_active"), {"id": data.domain_id}
        ).scalar_one_or_none():
            raise ServiceError(404, "Domain not found")
        row = repo.resolve_profile(conn, data, data.person_id, None, data.domain_id, actor.user_id)
        if not manages(actor, row["domain_id"]):
            raise ServiceError(404, "Donor not found")
        append_audit(conn, actor.user_id, "donor.create", "donor", row["id"])
        return summary(row)


def get(engine: Engine, actor: Principal, donor_id: UUID, request_id: UUID | None) -> DonorDetail:
    require(actor, "donor.view")
    with engine.begin() as conn:
        row = repo.get_donor(conn, donor_id)
        if not donor_access(conn, actor, row, request_id):
            raise ServiceError(404, "Donor not found")
        append_audit(conn, actor.user_id, "donor.read", "donor", donor_id)
        return detail(row)


def update(engine: Engine, actor: Principal, donor_id: UUID, data: DonorUpdate) -> DonorDetail:
    require(actor, "donor.manage")
    with engine.begin() as conn:
        repo.lock_identity(conn, data)
        row = repo.get_donor(conn, donor_id, lock=True)
        if not manages(actor, row["domain_id"]):
            raise ServiceError(404, "Donor not found")
        if row["version"] != data.version:
            raise ServiceError(409, "Donor version conflict")
        if (
            row["member_user_id"]
            and not repo.identity_matches(row, data)
            and not actor.can("users.manage")
        ):
            raise ServiceError(403, "Linked member identity requires user administration")
        repo.lock_identity(conn, data)
        if any(p["id"] != row["person_id"] for p in repo.candidates(conn, data)):
            raise ServiceError(409, "Ambiguous contact identity")
        conn.execute(
            text("""
            UPDATE people SET full_name=:full_name,email=:email,phone=:phone,
                is_student=:is_student,roll_number=:roll_number WHERE id=:person
        """),
            {**data.model_dump(), "person": row["person_id"]},
        )
        conn.execute(
            text("""
            UPDATE donor_profiles SET blood_group=:blood_group,interval_category=:interval_category,
                is_active=:is_active WHERE id=:id
        """),
            {**data.model_dump(), "id": donor_id},
        )
        append_audit(
            conn,
            actor.user_id,
            "donor.update",
            "donor",
            donor_id,
            {"fields": sorted(data.model_fields_set)},
        )
        return detail(repo.get_donor(conn, donor_id))
