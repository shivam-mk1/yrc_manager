from sqlalchemy import text

MEMBERS = """
 SELECT u.id,p.full_name,r.name AS role,u.is_active,ud.is_active AS membership_active,
 ud.version AS membership_version,
 (SELECT COUNT(*) FROM request_volunteers rv JOIN blood_requests br ON br.id=rv.request_id
  WHERE rv.volunteer_user_id=u.id AND br.domain_id=:domain
   AND rv.participation_status NOT IN ('UNAVAILABLE','WITHDRAWN','DONE')) AS request_assignments,
 (SELECT COUNT(*) FROM task_assignees ta JOIN tasks t ON t.id=ta.task_id
  WHERE ta.user_id=u.id AND t.domain_id=:domain
   AND ta.assignment_status IN ('ASSIGNED','ACCEPTED')) AS task_assignments
 FROM users u JOIN people p ON p.id=u.person_id JOIN roles r ON r.id=u.role_id
 JOIN user_domains ud ON ud.user_id=u.id
 WHERE ud.domain_id=:domain AND r.name='Volunteer'
"""


def members(conn, params):
    condition = (
        """
 AND (:active IS NULL OR u.is_active=:active)
 AND (:membership IS NULL OR ud.is_active=:membership)
 AND (:target IS NULL OR u.id=:target)
 AND p.full_name ILIKE :search
 """.replace(":active IS NULL", "CAST(:active AS boolean) IS NULL")
        .replace(":membership IS NULL", "CAST(:membership AS boolean) IS NULL")
        .replace(":target IS NULL", "CAST(:target AS uuid) IS NULL")
    )
    return conn.execute(
        text(MEMBERS + condition + " ORDER BY p.full_name,u.id LIMIT :limit OFFSET :offset"), params
    ).mappings()


def assignment_rows(conn, user, limit, offset, starts=None, ends=None):
    return conn.execute(
        text("""
        SELECT * FROM (
          SELECT 'REQUEST' AS source,rv.request_id AS id,'Blood request' AS title,
            rv.participation_status AS status,br.created_at AS starts_at,
            NULL::timestamptz AS ends_at
          FROM request_volunteers rv JOIN blood_requests br ON br.id=rv.request_id
          WHERE rv.volunteer_user_id=:user
          UNION ALL
          SELECT 'TASK',t.id,t.title,ta.assignment_status,t.due_at,t.due_at
          FROM task_assignees ta JOIN tasks t ON t.id=ta.task_id WHERE ta.user_id=:user
          UNION ALL
          SELECT 'EVENT',a.id,a.responsibility,a.status,a.starts_at,a.ends_at
          FROM event_allocations a WHERE a.user_id=:user
          UNION ALL
          SELECT 'MEETING',m.id,m.title,m.status,m.starts_at,m.ends_at
          FROM meetings m JOIN meeting_recipients mr ON mr.meeting_id=m.id
          WHERE mr.user_id=:user AND m.status='SCHEDULED' AND m.starts_at>=NOW()
        ) a WHERE (CAST(:starts AS timestamptz) IS NULL OR ends_at IS NULL OR ends_at>=:starts)
          AND (CAST(:ends AS timestamptz) IS NULL OR starts_at IS NULL OR starts_at<=:ends)
        ORDER BY starts_at ASC NULLS LAST,source,id LIMIT :limit OFFSET :offset
    """),
        {"user": user, "limit": limit, "offset": offset, "starts": starts, "ends": ends},
    ).mappings()
