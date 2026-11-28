import pytest
from pydantic import ValidationError

from yrc.modules.auth.contracts import InvitationAccept, Login
from yrc.modules.users.contracts import RolePermissionsUpdate, UserUpdate


def accept_data(**overrides):
    return {"token": "x" * 43, "password": "a long passphrase  ", "full_name": "Test Member",
            "phone": "+91 90000 00000", "is_student": False, **overrides}


def test_password_whitespace_is_preserved():
    password = "  a long passphrase  "
    assert InvitationAccept(**accept_data(password=password)).password == password
    assert Login(email="member@example.org", password=password).password == password


def test_students_require_roll_number():
    with pytest.raises(ValidationError):
        InvitationAccept(**accept_data(is_student=True))
    student = InvitationAccept(**accept_data(is_student=True, roll_number="  123  "))
    assert student.roll_number == "123"


def test_non_student_needs_no_roll_and_extraneous_roll_is_minimized():
    assert InvitationAccept(**accept_data()).roll_number is None
    assert InvitationAccept(**accept_data(roll_number="")).roll_number is None
    assert InvitationAccept(**accept_data(roll_number="not needed")).roll_number is None


@pytest.mark.parametrize("field,value", [
    ("password", "too short"), ("password", " " * 20), ("full_name", "   "),
    ("phone", "       "), ("token", "short"),
])
def test_bad_invitation_inputs_rejected(field, value):
    with pytest.raises(ValidationError):
        InvitationAccept(**accept_data(**{field: value}))


def test_unexpected_role_in_acceptance_is_rejected():
    with pytest.raises(ValidationError):
        InvitationAccept(**accept_data(role="Super Admin"))


def test_empty_admin_changes_rejected():
    with pytest.raises(ValidationError):
        UserUpdate()
    assert UserUpdate(is_active=False).is_active is False


def test_permission_edit_requires_reason_and_no_duplicates():
    with pytest.raises(ValidationError):
        RolePermissionsUpdate(permissions=["request.view"] * 2, reason="Routine policy change")
    with pytest.raises(ValidationError):
        RolePermissionsUpdate(permissions=[], reason=" " * 10)
