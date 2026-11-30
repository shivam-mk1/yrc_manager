from sqlalchemy import text


def snapshot(conn, notice_id):
    return conn.execute(
        text("""INSERT INTO notice_recipients(notice_id,user_id,role_snapshot,
      requires_ack_snapshot) SELECT n.id,u.id,r.name,n.requires_ack
      FROM notices n CROSS JOIN users u
      JOIN roles r ON r.id=u.role_id WHERE n.id=:id AND notice_eligible(n.id,u.id)
      ON CONFLICT DO NOTHING"""),
        {"id": notice_id},
    ).rowcount


def targeting(conn, notice):
    from yrc.modules.notices.contracts import Audience

    values = {}
    for table, column, key in [
        ("notice_audience_domains", "domain_id", "domain_ids"),
        ("notice_audience_roles", "role_id", "role_ids"),
        ("notice_audience_users", "user_id", "user_ids"),
    ]:
        values[key] = list(
            conn.execute(
                text(f"SELECT {column} FROM {table} WHERE notice_id=:id ORDER BY {column}"),
                {"id": notice["id"]},
            ).scalars()
        )
    return Audience(
        all_active=notice["include_all_active"],
        include_filter_members=notice["include_filter_members"],
        **values,
    )


def recipients(conn, notice_id, limit, offset, outstanding=False):
    return conn.execute(
        text("""SELECT r.*,a.acknowledged_at FROM notice_recipients r
      LEFT JOIN notice_acknowledgements a ON a.notice_id=r.notice_id AND a.user_id=r.user_id
      WHERE r.notice_id=:id AND (NOT :outstanding OR (r.requires_ack_snapshot
        AND a.user_id IS NULL)) ORDER BY r.user_id LIMIT :limit OFFSET :offset"""),
        {"id": notice_id, "limit": limit, "offset": offset, "outstanding": outstanding},
    ).mappings()
