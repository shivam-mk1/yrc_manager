from datetime import date, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from yrc.modules.donations.contracts import DonationCreate, GoodiesOverride
from yrc.modules.donations.match_contracts import MATCH_TRANSITIONS, MatchUpdate
from yrc.modules.donors.contracts import DonorIdentity
from yrc.modules.donors.intervals import add_calendar_months, organization_today, tracking


def identity(**changes):
    return {"full_name": " Synthetic Donor ", "email": "SYNTHETIC@example.org",
            "phone": "+91 (999) 000-0011", "is_student": False,
            "blood_group": "B+", "interval_category": "UNSPECIFIED", **changes}


@pytest.mark.parametrize("day,months,expected", [
    ("2024-01-15", 3, "2024-04-15"), ("2024-01-31", 3, "2024-04-30"),
    ("2023-11-30", 4, "2024-03-30"), ("2024-02-29", 12, "2025-02-28"),
    ("2023-10-31", 4, "2024-02-29"), ("2022-10-31", 4, "2023-02-28"),
    ("2024-12-31", 3, "2025-03-31"), ("2024-11-30", 4, "2025-03-30"),
])
def test_calendar_intervals(day, months, expected):
    assert add_calendar_months(date.fromisoformat(day), months) == date.fromisoformat(expected)


@pytest.mark.parametrize("months", [0, -1])
def test_nonpositive_interval_rejected(months):
    with pytest.raises(ValueError):
        add_calendar_months(date(2024, 1, 1), months)


def test_dynamic_tracking_and_no_medical_clearance():
    before = tracking(date(2024, 1, 31), "MALE", 3, date(2024, 4, 1))
    after = tracking(date(2024, 1, 31), "MALE", 3, date(2024, 5, 1))
    assert before["remaining_days"] == 29 and after["remaining_days"] == 0
    assert after["days_since_last_donation"] - before["days_since_last_donation"] == 30
    assert "not medical eligibility or clearance" in after["tracking_label"]
    assert tracking(date(2024, 1, 1), "UNSPECIFIED", None)["estimate_available"] is False
    assert tracking(None, None, None)["estimated_next_date"] is None


def test_donor_normalization_does_not_infer_category():
    donor = DonorIdentity(**identity())
    assert donor.full_name == "Synthetic Donor" and donor.email == "synthetic@example.org"
    assert donor.phone == "+919990000011" and donor.interval_category == "UNSPECIFIED"


@pytest.mark.parametrize("changes", [
    {"full_name": " "}, {"email": " "}, {"phone": " "}, {"phone": "abc1234567"},
    {"blood_group": "X+"}, {"interval_category": "UNKNOWN"},
    {"is_student": True}, {"is_student": True, "roll_number": " "},
    {"full_name": "Synthetic\x00Name"}, {"is_student": True, "roll_number": "2400\x001"},
])
def test_invalid_identity(changes):
    with pytest.raises(ValidationError):
        DonorIdentity(**identity(**changes))


def test_student_roll_and_non_student_no_roll_required():
    donor = DonorIdentity(**identity(is_student=True, roll_number=" 2400123 "))
    assert donor.roll_number == "2400123"
    assert DonorIdentity(**identity(roll_number="unnecessary")).roll_number is None


def donation(**changes):
    return {"idempotency_key": uuid4(), "domain_id": uuid4(), "donation_type": "SELF",
            "donation_date": organization_today(), "units_donated": 1, **changes}


@pytest.mark.parametrize("changes", [
    {"self_donor_user_id": uuid4()}, {"arranged_by_user_id": uuid4()},
    {"recorded_by_user_id": uuid4()}, {"person_id": uuid4()}, {"donor_profile_id": uuid4()},
    {"donor": identity()}, {"units_donated": 0}, {"units_donated": "1.001"},
    {"donation_date": organization_today() + timedelta(days=1)},
    {"request_donor_match_id": uuid4()}, {"donation_type": "ARRANGED"},
    {"domain_id": None},
])
def test_donation_spoofing_and_invalid_completion_rejected(changes):
    with pytest.raises(ValidationError):
        DonationCreate(**donation(**changes))


def test_retrospective_arranged_entry_permitted():
    data = DonationCreate(**donation(donation_type="ARRANGED", donor=identity(),
                                     donation_date=date(2020, 1, 1)))
    assert data.donor.interval_category == "UNSPECIFIED"


@pytest.mark.parametrize("status", ["DONATED", "INVALID", "IDENTIFIED"])
def test_standalone_completion_and_reset_rejected(status):
    with pytest.raises(ValidationError):
        MatchUpdate(status=status, version=1)


def test_match_transition_matrix():
    assert MATCH_TRANSITIONS["IDENTIFIED"] == {"CONTACTED", "DECLINED", "WITHDRAWN"}
    assert MATCH_TRANSITIONS["CONTACTED"] == {"CONFIRMED", "DECLINED", "WITHDRAWN"}
    assert MATCH_TRANSITIONS["CONFIRMED"] == {"DECLINED", "WITHDRAWN"}
    assert not MATCH_TRANSITIONS.get("DONATED")


@pytest.mark.parametrize("changes", [{"reason": " "}, {"reason": "oops"},
                                      {"reason": "Synthetic\x00correction"},
                                      {"status": "PROVIDED"}, {"version": 0}])
def test_override_cannot_shortcut_distribution(changes):
    with pytest.raises(ValidationError):
        GoodiesOverride(**{"status": "PENDING", "version": 2,
                          "reason": "Synthetic correction", **changes})
