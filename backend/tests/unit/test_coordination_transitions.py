from uuid import uuid4

import pytest
from pydantic import ValidationError

from yrc.modules.requests.coordination_contracts import JoinRequest, ParticipationUpdate, TagCreate
from yrc.modules.requests.transitions import can_join, can_report


@pytest.mark.parametrize("current,target", [
    ("NOTIFIED", "ACKNOWLEDGED"), ("NOTIFIED", "UNAVAILABLE"),
    ("ACKNOWLEDGED", "WORKING"), ("ACKNOWLEDGED", "WITHDRAWN"),
    ("ACKNOWLEDGED", "UNAVAILABLE"), ("WORKING", "DONOR_FOUND"),
    ("WORKING", "WITHDRAWN"), ("DONOR_FOUND", "WORKING"), ("DONOR_FOUND", "WITHDRAWN"),
])
def test_allowed_self_transitions(current, target):
    assert can_report(current, target, True)


@pytest.mark.parametrize("current,target", [
    ("NOTIFIED", "DONOR_FOUND"), ("NOTIFIED", "WORKING"), ("WORKING", "DONE"),
    ("DONOR_FOUND", "DONE"), ("WITHDRAWN", "WORKING"), ("UNAVAILABLE", "ACKNOWLEDGED"),
    ("DONE", "WORKING"), ("WORKING", "WORKING"), ("WORKING", "NOTIFIED"),
])
def test_impossible_reports_rejected(current, target):
    assert not can_report(current, target, True)


@pytest.mark.parametrize("target", ["ACKNOWLEDGED", "UNAVAILABLE"])
def test_removed_assignment_cannot_be_acknowledged_or_declined(target):
    assert not can_report("NOTIFIED", target, False)


@pytest.mark.parametrize("current", [None, "NOTIFIED", "WITHDRAWN", "UNAVAILABLE"])
def test_independent_join_and_rejoin_require_no_active_tag(current):
    assert can_join(current, False)
    assert not can_join(current, True)


@pytest.mark.parametrize("current", ["ACKNOWLEDGED", "WORKING", "DONOR_FOUND", "DONE"])
def test_duplicate_or_completed_join_rejected(current):
    assert not can_join(current, False)


def test_identity_and_status_are_not_client_controlled():
    assert TagCreate(volunteer_user_id=uuid4()).expected_tag_version == 0
    with pytest.raises(ValidationError):
        TagCreate(volunteer_user_id=uuid4(), expected_tag_version=-1)
    with pytest.raises(ValidationError):
        TagCreate(volunteer_user_id=uuid4(), tagged_by_user_id=uuid4())
    with pytest.raises(ValidationError):
        JoinRequest(volunteer_user_id=uuid4())
    with pytest.raises(ValidationError):
        ParticipationUpdate(status="DONE", version=1)
    with pytest.raises(ValidationError):
        ParticipationUpdate(status="WORKING", version=0)
    with pytest.raises(ValidationError):
        ParticipationUpdate(status="WORKING", version=1, volunteer_user_id=uuid4())
