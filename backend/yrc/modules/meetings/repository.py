from sqlalchemy import text


def snapshot(conn, meeting_id):
    return conn.execute(
        text("""
      INSERT INTO meeting_recipients(meeting_id,user_id,role_snapshot,is_mandatory_snapshot)
      SELECT m.id,u.id,r.name,m.is_mandatory FROM meetings m CROSS JOIN users u
      JOIN roles r ON r.id=u.role_id WHERE m.id=:id AND u.is_active AND (
        EXISTS(SELECT 1 FROM meeting_audience_users a WHERE a.meeting_id=m.id AND a.user_id=u.id)
        OR (m.include_domain_members AND EXISTS(SELECT 1 FROM user_domains ud
          JOIN meeting_audience_domains d ON d.domain_id=ud.domain_id
          JOIN domains active_domain ON active_domain.id=ud.domain_id AND active_domain.is_active
          WHERE d.meeting_id=m.id AND ud.user_id=u.id AND ud.is_active)
          AND (NOT EXISTS(SELECT 1 FROM meeting_audience_roles WHERE meeting_id=m.id)
             OR EXISTS(SELECT 1 FROM meeting_audience_roles
               WHERE meeting_id=m.id AND role_id=u.role_id))))
      ON CONFLICT DO NOTHING
    """),
        {"id": meeting_id},
    ).rowcount


def targeting(conn, meeting_id):
    from yrc.modules.meetings.contracts import Audience

    values = {}
    for table, column, key in [
        ("meeting_audience_domains", "domain_id", "domain_ids"),
        ("meeting_audience_roles", "role_id", "role_ids"),
        ("meeting_audience_users", "user_id", "user_ids"),
    ]:
        # Internal fixed identifiers only. Configured target count is contract-bounded.
        values[key] = list(
            conn.execute(
                text(f"SELECT {column} FROM {table} WHERE meeting_id=:id ORDER BY {column}"),
                {"id": meeting_id},
            ).scalars()
        )
    include = conn.execute(
        text("SELECT include_domain_members FROM meetings WHERE id=:id"), {"id": meeting_id}
    ).scalar_one()
    return Audience(include_domain_members=include, **values)
