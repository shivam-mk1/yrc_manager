from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from yrc.modules.meetings.contracts import AbsenceCreate, Audience, MeetingCreate


@pytest.mark.parametrize(
    "changes",
    [
        {"meeting_url": None},
        {"meeting_url": "javascript:unsafe"},
        {"meeting_mode": "OFFLINE", "venue": " "},
        {"starts_at": "2024-01-01T12:00:00"},
        {"title": " "},
        {"created_by_user_id": str(uuid4())},
    ],
)
def test_meeting_contract_invalid(changes):
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        MeetingCreate(
            **{
                **dict(
                    domain_id=uuid4(),
                    title="Meeting",
                    meeting_mode="ONLINE",
                    meeting_url="https://example.org/meeting",
                    starts_at=now,
                    ends_at=now + timedelta(hours=1),
                ),
                **changes,
            }
        )


def test_audience_selected_only_and_absence_reason():
    with pytest.raises(ValidationError):
        Audience(include_domain_members=False)
    with pytest.raises(ValidationError):
        AbsenceCreate(reason="        ")
