from uuid import uuid4

import pytest

from yrc.modules.access.policy import (
    ROLE_LEVELS,
    Principal,
    can_assign_role,
    can_manage_user,
)


def principal(role, grants=(), domains=()):
    return Principal(uuid4(), uuid4(), role, frozenset(grants), frozenset(domains))


def test_hierarchy_matches_agreed_order():
    assert sorted(ROLE_LEVELS, key=ROLE_LEVELS.get, reverse=True) == [
        "Super Admin", "YRC Admin", "Coordinator", "Domain Lead", "Volunteer",
    ]


@pytest.mark.parametrize("role", ROLE_LEVELS)
def test_hierarchy_never_implies_grants(role):
    actor = principal(role)
    assert not actor.can("goodies.mark_provided")
    assert not actor.can("request.tag_volunteers")
    assert not can_assign_role(actor, "Volunteer")


def test_coordinator_can_be_delegated_operations_without_routine_goodies():
    actor = principal("Coordinator", ["request.manage", "request.tag_volunteers", "goodies.view"])
    assert actor.can("request.tag_volunteers")
    assert actor.manages_domain(uuid4())
    assert actor.can("goodies.view")
    assert not actor.can("goodies.mark_provided")


def test_lead_has_only_own_domain_scope():
    own, other = uuid4(), uuid4()
    actor = principal("Domain Lead", ["request.manage"], [own])
    assert actor.manages_domain(own)
    assert not actor.manages_domain(other)


def test_volunteer_membership_does_not_confer_domain_management():
    domain = uuid4()
    assert not principal("Volunteer", domains=[domain]).manages_domain(domain)


@pytest.mark.parametrize("target", ["Volunteer", "Domain Lead", "Coordinator"])
def test_yrc_admin_can_assign_lower_roles(target):
    assert can_assign_role(principal("YRC Admin", ["roles.manage"]), target)


@pytest.mark.parametrize("target", ["YRC Admin", "Super Admin", "unknown"])
def test_yrc_admin_cannot_assign_peer_or_system_role(target):
    assert not can_assign_role(principal("YRC Admin", ["roles.manage"]), target)


def test_admin_cannot_modify_self_or_peer_even_with_grants():
    actor = principal("YRC Admin", ["users.manage", "roles.manage"])
    assert not can_manage_user(actor, actor.user_id, "YRC Admin")
    assert not can_manage_user(actor, uuid4(), "YRC Admin")
    assert not can_manage_user(actor, uuid4(), "Super Admin")
    assert can_manage_user(actor, uuid4(), "Coordinator")


@pytest.mark.parametrize("role", ["Volunteer", "Domain Lead", "Coordinator"])
def test_operational_roles_cannot_escalate_even_if_wrongly_granted_admin_permissions(role):
    actor = principal(role, ["users.manage", "roles.manage"])
    assert not can_assign_role(actor, "Super Admin")
    assert not can_manage_user(actor, uuid4(), "Volunteer")


def test_super_admin_can_provision_administrators_but_cannot_disable_self():
    actor = principal("Super Admin", ["users.manage", "roles.manage"])
    assert can_assign_role(actor, "Super Admin")
    assert can_manage_user(actor, uuid4(), "YRC Admin")
    assert not can_manage_user(actor, actor.user_id, "Super Admin")
