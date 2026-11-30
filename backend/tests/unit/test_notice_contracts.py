from uuid import uuid4

import pytest
from pydantic import ValidationError

from yrc.core.csv_export import render_csv, safe_cell
from yrc.modules.notices.contracts import Audience, NoticeCreate


@pytest.mark.parametrize(
    "changes",
    [
        {"title": " "},
        {"body": " "},
        {"created_by_user_id": str(uuid4())},
        {"expires_at": "2027-01-01T10:00:00"},
    ],
)
def test_notice_contract(changes):
    with pytest.raises(ValidationError):
        NoticeCreate(**{"title": "Notice", "body": "Safe body", **changes})


@pytest.mark.parametrize(
    "target",
    [
        {"all_active": True, "user_ids": [str(uuid4())]},
        {"include_filter_members": False},
        {"role_ids": [1, 1]},
    ],
)
def test_notice_targeting_contract(target):
    with pytest.raises(ValidationError):
        Audience(**target)


@pytest.mark.parametrize("value", ["=1+1", " +cmd", "-10", "@SUM(A1)", "\tformula", "\rtext"])
def test_csv_formula_safety(value):
    assert safe_cell(value).startswith("'")
    assert value in render_csv(["value"], [(value,)])
