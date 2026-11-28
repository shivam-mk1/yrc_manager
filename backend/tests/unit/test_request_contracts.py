from uuid import uuid4

import pytest
from pydantic import ValidationError

from yrc.modules.ocr.providers import DisabledProvider, parse_labeled_text
from yrc.modules.requests.contracts import RequestCreate, Summary


def valid(**overrides):
    return {"requisition_file_id": uuid4(), "ocr_extraction_id": uuid4(), "domain_id": uuid4(),
            "patient_name": "Synthetic", "required_blood_group": "B+", "component_type": "RDP",
            "units_required": "2", "hospital_name": "Synthetic Hospital", **overrides}


@pytest.mark.parametrize("field,value", [
    ("patient_name", " "), ("hospital_name", ""), ("units_required", 0),
    ("units_required", "1.001"), ("units_required", "1000"),
    ("required_blood_group", "unknown"), ("component_type", "unrecognized"),
    ("required_by", "2026-11-28T12:00:00"), ("requisition_file_id", None),
])
def test_incomplete_or_invalid_review_rejected(field, value):
    with pytest.raises(ValidationError):
        RequestCreate(**valid(**{field: value}))


def test_no_approval_or_creator_fields_from_client():
    with pytest.raises(ValidationError):
        RequestCreate(**valid(status="OPEN"))
    with pytest.raises(ValidationError):
        RequestCreate(**valid(created_by_user_id=uuid4()))


def test_reviewed_fields_and_aware_dates():
    reviewed = RequestCreate(**valid(
        patient_name="  Synthetic  ", required_by="2026-11-28T12:00:00+05:30"
    ))
    assert reviewed.patient_name == "Synthetic"
    assert reviewed.required_by.utcoffset().total_seconds() == 19800


def test_summary_contract_excludes_sensitive_fields():
    assert not set(Summary.model_fields) & {
        "patient_name", "attendant_phone", "attendant_name", "requisition_file_id",
        "ocr_extraction_id", "additional_notes", "hospital_address",
    }


def test_ocr_parser_does_not_invent_unlabeled_values():
    result = parse_labeled_text("Ambiguous name\nBlood group: b +\nComponent: whole blood", 0.7)
    assert result.fields == {"required_blood_group": "B+", "component_type": "WHOLE_BLOOD"}
    assert result.confidence["required_blood_group"] == 0.7


def test_disabled_ocr_does_not_return_fake_values():
    with pytest.raises(RuntimeError):
        DisabledProvider().extract(b"anything", "image/png")
