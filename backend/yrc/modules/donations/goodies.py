from datetime import date
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Engine, text

from yrc.modules.access.policy import Principal
from yrc.modules.donations.contracts import DonationSummary
from yrc.modules.donations.service import present
from yrc.modules.donors.policy import manages, require


class GoodiesPage(BaseModel):
    items: list[DonationSummary]
    pending: int
    provided: int
    limit: int
    offset: int


def listing(engine: Engine, actor: Principal, status: str | None, donor: UUID | None,
            group: str | None, donated_on: date | None, limit: int, offset: int) -> GoodiesPage:
    require(actor, "goodies.view")
    predicate = """
        (:global OR domain_id=ANY(CAST(:domains AS uuid[])))
        AND (CAST(:donor AS uuid) IS NULL OR donor_profile_id=:donor)
        AND (CAST(:group AS text) IS NULL OR blood_group_snapshot=:group)
        AND (CAST(:date AS date) IS NULL OR donation_date=:date)
    """
    values = {"global": manages(actor, None), "domains": list(actor.domain_ids), "donor": donor,
              "group": group, "date": donated_on, "status": status,
              "limit": limit, "offset": offset}
    with engine.connect() as conn:
        counts = conn.execute(text("SELECT goodies_status,COUNT(*) AS n FROM donations WHERE "
                                   + predicate + " GROUP BY goodies_status"), values).mappings()
        totals = {r["goodies_status"]: r["n"] for r in counts}
        rows = conn.execute(text("SELECT * FROM donations WHERE " + predicate + """
            AND (CAST(:status AS text) IS NULL OR goodies_status=:status)
            ORDER BY donation_date DESC,id DESC LIMIT :limit OFFSET :offset
        """), values).mappings()
        return GoodiesPage(items=[present(r, actor) for r in rows],
                           pending=totals.get("PENDING", 0),
                           provided=totals.get("PROVIDED", 0), limit=limit, offset=offset)
