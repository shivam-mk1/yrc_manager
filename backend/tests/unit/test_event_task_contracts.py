from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from yrc.modules.events.contracts import AllocationCreate, EventCreate
from yrc.modules.tasks.contracts import TaskCreate


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", " "),
        ("volunteer_target", -1),
        ("event_type", "FAKE"),
        ("starts_at", "2024-01-01T12:00:00"),
        ("created_by_user_id", str(uuid4())),
    ],
)
def test_event_contract(field, value):
    now = datetime.now(UTC)
    data = dict(
        domain_id=uuid4(),
        title="Synthetic camp",
        event_type="BLOOD_CAMP",
        starts_at=now,
        ends_at=now + timedelta(hours=1),
        registration_opens_at=now - timedelta(days=2),
        registration_closes_at=now - timedelta(days=1),
    )
    with pytest.raises(ValidationError):
        EventCreate(**{**data, field: value})


def test_shift_order_and_blank_task():
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        AllocationCreate(
            registration_id=uuid4(), responsibility="Setup", starts_at=now, ends_at=now
        )
    with pytest.raises(ValidationError):
        TaskCreate(domain_id=uuid4(), title=" ")
