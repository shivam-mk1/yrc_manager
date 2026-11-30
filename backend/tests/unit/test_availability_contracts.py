from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from yrc.modules.volunteers.contracts import MembershipUpdate, WindowCreate


@pytest.mark.parametrize("case", ["naive", "reversed", "equal", "status", "spoof"])
def test_availability_contract_rejects_unsafe_input(case):
    start = datetime.now(UTC) + timedelta(days=1)
    data = {"starts_at": start, "ends_at": start + timedelta(hours=1)}
    if case == "naive":
        data["starts_at"] = start.replace(tzinfo=None)
    elif case == "reversed":
        data["ends_at"] = start - timedelta(hours=1)
    elif case == "equal":
        data["ends_at"] = start
    elif case == "status":
        data["status"] = "WORKING"
    else:
        data["user_id"] = "spoof"
    with pytest.raises(ValidationError):
        WindowCreate(**data)


def test_membership_cannot_change_role():
    with pytest.raises(ValidationError):
        MembershipUpdate(is_active=True, version=0, role="Super Admin")
