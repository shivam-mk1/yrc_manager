from sqlalchemy import text

from yrc.core import operations as op
from yrc.core.errors import ServiceError
from yrc.modules.audit.repository import append_audit
from yrc.modules.notifications.emitter import emit
from yrc.modules.tasks.contracts import (
    Assignee,
    AssigneePage,
    Task,
    TaskActivity,
    TaskActivityPage,
    TaskPage,
    TaskReport,
)

TRANSITIONS = {"OPEN": {"IN_PROGRESS", "CANCELLED"}, "IN_PROGRESS": {"COMPLETED", "CANCELLED"}}
ASSIGNMENT_TRANSITIONS = {
    "ASSIGNED": {"ACCEPTED", "DECLINED", "CANCELLED"},
    "ACCEPTED": {"COMPLETED", "CANCELLED"},
}


def row(conn, actor, task_id, *, manage=False, lock=False):
    permission = "tasks.manage" if manage else "tasks.view"
    op.require(actor, permission)
    task = (
        conn.execute(
            text("SELECT * FROM tasks WHERE id=:id" + (" FOR UPDATE" if lock else "")),
            {"id": task_id},
        )
        .mappings()
        .first()
    )
    if task is None or task["domain_id"] is None:
        raise ServiceError(404, "Task not found")
    if manage:
        op.domain(conn, actor, task["domain_id"], permission)
    elif not (actor.can("tasks.manage") and actor.manages_domain(task["domain_id"])):
        if not conn.execute(
            text("SELECT 1 FROM task_assignees WHERE task_id=:task AND user_id=:user"),
            {"task": task_id, "user": actor.user_id},
        ).scalar_one_or_none():
            raise ServiceError(404, "Task not found")
    return task


def log(conn, actor, task, action, old=None, target=None, assignment=None):
    current = assignment or task
    state = current["assignment_status"] if assignment else task["status"]
    conn.execute(
        text("""INSERT INTO task_activity(task_id,actor_user_id,target_user_id,event_type,
        old_status,new_status,version) VALUES (:id,:actor,:target,:event,:old,:new,:version)"""),
        {
            "id": task["id"],
            "actor": actor.user_id,
            "target": target,
            "event": action,
            "old": old,
            "new": state,
            "version": current["version"],
        },
    )
    append_audit(
        conn,
        actor.user_id,
        "tasks." + action.lower(),
        "task",
        task["id"],
        {"target_user_id": str(target) if target else None, "version": current["version"]},
    )


def create(engine, actor, data):
    with engine.begin() as conn:
        op.domain(conn, actor, data.domain_id, "tasks.manage")
        if data.event_id:
            event = (
                conn.execute(
                    text("SELECT * FROM events WHERE id=:id FOR SHARE"), {"id": data.event_id}
                )
                .mappings()
                .first()
            )
            if event is None or event["domain_id"] != data.domain_id:
                raise ServiceError(404, "Event not found")
            if event["status"] in {"CANCELLED", "COMPLETED"}:
                raise ServiceError(409, "Event is closed")
        task = (
            conn.execute(
                text("""INSERT INTO tasks(domain_id,event_id,title,description,priority,
          due_at,created_by_user_id) VALUES (:domain_id,:event_id,:title,:description,:priority,
          :due_at,:actor) RETURNING *"""),
                {**data.model_dump(), "actor": actor.user_id},
            )
            .mappings()
            .one()
        )
        log(conn, actor, task, "CREATED")
        return Task(**task)


def listing(engine, actor, domain_id, limit, offset, status=None):
    with engine.connect() as conn:
        op.require(actor, "tasks.view")
        manager = actor.can("tasks.manage") and actor.manages_domain(domain_id)
        if manager:
            op.domain(conn, actor, domain_id, "tasks.manage")
        elif domain_id not in actor.domain_ids:
            raise ServiceError(404, "Domain not found")
        rows = conn.execute(
            text("""SELECT t.* FROM tasks t WHERE t.domain_id=:domain
          AND (:manager OR EXISTS(SELECT 1 FROM task_assignees a
             WHERE a.task_id=t.id AND a.user_id=:user))
          AND (CAST(:status AS text) IS NULL OR t.status=:status)
          ORDER BY t.created_at DESC,t.id LIMIT :limit OFFSET :offset"""),
            {
                "domain": domain_id,
                "manager": manager,
                "user": actor.user_id,
                "status": status,
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
        return TaskPage(items=[Task(**r) for r in rows], limit=limit, offset=offset)


def detail(engine, actor, task_id):
    with engine.connect() as conn:
        return Task(**row(conn, actor, task_id))


def update(engine, actor, task_id, data):
    with engine.begin() as conn:
        old = row(conn, actor, task_id, manage=True, lock=True)
        op.version(old, data.version)
        if old["status"] in {"COMPLETED", "CANCELLED"}:
            raise ServiceError(409, "Task is closed")
        task = (
            conn.execute(
                text("""UPDATE tasks SET title=:title,description=:description,
          priority=:priority,due_at=:due_at WHERE id=:id RETURNING *"""),
                {**data.model_dump(), "id": task_id},
            )
            .mappings()
            .one()
        )
        log(conn, actor, task, "UPDATED", old["status"])
        return Task(**task)


def transition(engine, actor, task_id, data):
    with engine.begin() as conn:
        old = row(conn, actor, task_id, manage=True, lock=True)
        op.version(old, data.version)
        if data.status not in TRANSITIONS.get(old["status"], set()):
            raise ServiceError(422, "Invalid task transition")
        if data.status == "CANCELLED" and len((data.reason or "").strip()) < 8:
            raise ServiceError(422, "Meaningful cancellation reason required")
        if (
            data.status == "COMPLETED"
            and conn.execute(
                text("""SELECT 1 FROM task_assignees
          WHERE task_id=:id AND assignment_status IN ('ASSIGNED','ACCEPTED') LIMIT 1"""),
                {"id": task_id},
            ).scalar_one_or_none()
        ):
            raise ServiceError(409, "Unfinished assignments remain")
        task = (
            conn.execute(
                text(
                    "UPDATE tasks SET status=:status,cancellation_reason=:reason "
                    "WHERE id=:id RETURNING *"
                ),
                {
                    "id": task_id,
                    "status": data.status,
                    "reason": data.reason.strip() if data.status == "CANCELLED" else None,
                },
            )
            .mappings()
            .one()
        )
        log(conn, actor, task, "STATE_CHANGED", old["status"])
        if data.status == "CANCELLED":
            assignments = (
                conn.execute(
                    text("""SELECT * FROM task_assignees WHERE task_id=:id
              AND assignment_status IN ('ASSIGNED','ACCEPTED') ORDER BY user_id FOR UPDATE"""),
                    {"id": task_id},
                )
                .mappings()
                .all()
            )
            for assignment in assignments:
                saved = (
                    conn.execute(
                        text(
                            "UPDATE task_assignees SET assignment_status='CANCELLED' "
                            "WHERE task_id=:task AND user_id=:user RETURNING *"
                        ),
                        {"task": task_id, "user": assignment["user_id"]},
                    )
                    .mappings()
                    .one()
                )
                log(
                    conn,
                    actor,
                    task,
                    "ASSIGNMENT_CANCELLED",
                    assignment["assignment_status"],
                    saved["user_id"],
                    saved,
                )
                emit(
                    conn,
                    saved["user_id"],
                    "TASK_UPDATED",
                    task_id,
                    f"task:{task_id}:{saved['user_id']}:{saved['version']}",
                )
        return Task(**task)


def assign(engine, actor, task_id, data):
    with engine.begin() as conn:
        task = row(conn, actor, task_id, manage=True, lock=True)
        if task["status"] in {"COMPLETED", "CANCELLED"}:
            raise ServiceError(409, "Task is closed")
        op.volunteer(conn, data.user_id, task["domain_id"])
        old = (
            conn.execute(
                text(
                    "SELECT * FROM task_assignees WHERE task_id=:task AND user_id=:user FOR UPDATE"
                ),
                {"task": task_id, "user": data.user_id},
            )
            .mappings()
            .first()
        )
        if (old["version"] if old else 0) != data.version:
            raise ServiceError(409, "Assignment version conflict")
        if old and old["assignment_status"] not in {"DECLINED", "CANCELLED"}:
            raise ServiceError(409, "Already assigned")
        params = {"task": task_id, "user": data.user_id, "actor": actor.user_id}
        if old:
            sql = """UPDATE task_assignees SET assignment_status='ASSIGNED',
              assigned_by_user_id=:actor,
             assigned_at=NOW() WHERE task_id=:task AND user_id=:user RETURNING *"""
        else:
            sql = """INSERT INTO task_assignees(task_id,user_id,assigned_by_user_id)
             VALUES (:task,:user,:actor) RETURNING *"""
        saved = conn.execute(text(sql), params).mappings().one()
        log(
            conn,
            actor,
            task,
            "ASSIGNED",
            old["assignment_status"] if old else None,
            data.user_id,
            saved,
        )
        emit(
            conn,
            data.user_id,
            "TASK_ASSIGNED",
            task_id,
            f"task:{task_id}:{data.user_id}:{saved['version']}",
        )
        return Assignee(**saved)


def change_assignment(engine, actor, task_id, user_id, data):
    manager = actor.can("tasks.manage")
    if not manager:
        op.require(actor, "tasks.respond")
        if actor.user_id != user_id:
            raise ServiceError(404, "Assignment not found")
    with engine.begin() as conn:
        task = row(conn, actor, task_id, manage=manager, lock=True)
        old = (
            conn.execute(
                text(
                    "SELECT * FROM task_assignees WHERE task_id=:task AND user_id=:user FOR UPDATE"
                ),
                {"task": task_id, "user": user_id},
            )
            .mappings()
            .first()
        )
        if old is None:
            raise ServiceError(404, "Assignment not found")
        op.version(old, data.version)
        if task["status"] in {"COMPLETED", "CANCELLED"}:
            raise ServiceError(409, "Task is closed")
        if manager and data.status != "CANCELLED" or not manager and data.status == "CANCELLED":
            raise ServiceError(403, "Operation is not permitted")
        if data.status not in ASSIGNMENT_TRANSITIONS.get(old["assignment_status"], set()):
            raise ServiceError(422, "Invalid assignment transition")
        saved = (
            conn.execute(
                text(
                    "UPDATE task_assignees SET assignment_status=:status "
                    "WHERE task_id=:task AND user_id=:user RETURNING *"
                ),
                {"task": task_id, "user": user_id, "status": data.status},
            )
            .mappings()
            .one()
        )
        log(conn, actor, task, "ASSIGNMENT_CHANGED", old["assignment_status"], user_id, saved)
        state = None
        if data.status == "ACCEPTED" and task["status"] == "OPEN":
            state = "IN_PROGRESS"
        elif (
            data.status == "COMPLETED"
            and task["status"] == "IN_PROGRESS"
            and not conn.execute(
                text(
                    "SELECT 1 FROM task_assignees WHERE task_id=:task AND "
                    "assignment_status IN ('ASSIGNED','ACCEPTED') LIMIT 1"
                ),
                {"task": task_id},
            ).scalar_one_or_none()
        ):
            state = "COMPLETED"
        if state:
            updated = (
                conn.execute(
                    text("UPDATE tasks SET status=:status WHERE id=:id RETURNING *"),
                    {"id": task_id, "status": state},
                )
                .mappings()
                .one()
            )
            log(conn, actor, updated, "STATE_CHANGED", task["status"])
        return Assignee(**saved)


def assignees(engine, actor, task_id, limit, offset):
    with engine.connect() as conn:
        task = row(conn, actor, task_id)
        manager = actor.can("tasks.manage") and actor.manages_domain(task["domain_id"])
        rows = conn.execute(
            text(
                "SELECT * FROM task_assignees WHERE task_id=:task "
                "AND (:manager OR user_id=:user) ORDER BY assigned_at,user_id "
                "LIMIT :limit OFFSET :offset"
            ),
            {
                "task": task_id,
                "manager": manager,
                "user": actor.user_id,
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
        return AssigneePage(items=[Assignee(**r) for r in rows], limit=limit, offset=offset)


def history(engine, actor, task_id, limit, offset):
    with engine.connect() as conn:
        task = row(conn, actor, task_id)
        manager = actor.can("tasks.manage") and actor.manages_domain(task["domain_id"])
        rows = conn.execute(
            text(
                "SELECT * FROM task_activity WHERE task_id=:task "
                "AND (:manager OR target_user_id=:user OR target_user_id IS NULL) "
                "ORDER BY id DESC LIMIT :limit OFFSET :offset"
            ),
            {
                "task": task_id,
                "manager": manager,
                "user": actor.user_id,
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
        return TaskActivityPage(items=[TaskActivity(**r) for r in rows], limit=limit, offset=offset)


def report(engine, actor, domain_id, starts, ends):
    if starts and ends and ends <= starts:
        raise ServiceError(422, "Invalid date interval")
    with engine.connect() as conn:
        op.domain(conn, actor, domain_id, "reports.view")
        rows = conn.execute(
            text("""SELECT status,COUNT(*) FROM tasks WHERE domain_id=:domain
          AND (CAST(:starts AS timestamptz) IS NULL OR created_at>=:starts)
          AND (CAST(:ends AS timestamptz) IS NULL OR created_at<:ends) GROUP BY status"""),
            {"domain": domain_id, "starts": starts, "ends": ends},
        )
        return TaskReport(counts=dict(rows.tuples().all()))
