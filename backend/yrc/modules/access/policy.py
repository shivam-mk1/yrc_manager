"""Pure authorization rules shared by HTTP services and tests.

Hierarchy restricts administrative escalation; it never grants implicit permissions.
"""
from dataclasses import dataclass
from uuid import UUID

ROLE_LEVELS = {
    "Volunteer": 1,
    "Domain Lead": 2,
    "Coordinator": 3,
    "YRC Admin": 4,
    "Super Admin": 5,
}


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    session_id: UUID
    role: str
    permissions: frozenset[str]
    domain_ids: frozenset[UUID]

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def manages_domain(self, domain_id: UUID) -> bool:
        return self.role in {"Coordinator", "YRC Admin", "Super Admin"} or (
            self.role == "Domain Lead" and domain_id in self.domain_ids
        )


def can_assign_role(actor: Principal, target_role: str) -> bool:
    if not actor.can("roles.manage") or target_role not in ROLE_LEVELS:
        return False
    if actor.role == "Super Admin":
        return True
    return actor.role == "YRC Admin" and ROLE_LEVELS[target_role] < ROLE_LEVELS[actor.role]


def can_manage_user(actor: Principal, target_id: UUID, target_role: str) -> bool:
    if not actor.can("users.manage") or actor.user_id == target_id:
        return False
    if actor.role == "Super Admin":
        return True
    return actor.role == "YRC Admin" and ROLE_LEVELS.get(target_role, 99) < 4
