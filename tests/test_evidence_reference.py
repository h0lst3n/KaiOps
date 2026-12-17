import json

import pytest
from pydantic import ValidationError

from engineering_ops_agent.schemas import Evidence, EvidenceReference

VALID_REFERENCE = {"source_id": "LOG-001", "excerpt": "Connection timed out."}


def test_evidence_reference_accepts_valid_fields():
    reference = EvidenceReference.model_validate(VALID_REFERENCE)

    assert reference.model_dump() == VALID_REFERENCE


@pytest.mark.parametrize("field", ["source_id", "excerpt"])
def test_evidence_reference_requires_both_fields(field: str):
    payload = VALID_REFERENCE.copy()
    del payload[field]

    with pytest.raises(ValidationError) as exc_info:
        EvidenceReference.model_validate(payload)

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == "missing"


@pytest.mark.parametrize("field", ["source_id", "excerpt"])
@pytest.mark.parametrize(
    ("value", "error_type"),
    [
        (None, "string_type"),
        (123, "string_type"),
        (True, "string_type"),
        (["LOG-001"], "string_type"),
        ({"value": "LOG-001"}, "string_type"),
        ("", "string_pattern_mismatch"),
        ("   ", "string_pattern_mismatch"),
        ("\t\n\r", "string_pattern_mismatch"),
        ("\u00a0\u2003\u3000", "string_pattern_mismatch"),
    ],
    ids=[
        "null",
        "number",
        "boolean",
        "array",
        "object",
        "empty",
        "spaces",
        "tabs-and-newlines",
        "unicode-whitespace",
    ],
)
def test_evidence_reference_rejects_invalid_values(field, value, error_type):
    with pytest.raises(ValidationError) as exc_info:
        EvidenceReference.model_validate({**VALID_REFERENCE, field: value})

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == error_type


def test_evidence_reference_preserves_original_strings_through_json_round_trip():
    payload = {
        "source_id": " \tLOG-α  001\n ",
        "excerpt": " \tÉchec de connexion  à la base\n再試行\t250 ms\r\n ",
    }

    reference = EvidenceReference.model_validate(payload)
    serialized = reference.model_dump_json()
    restored = EvidenceReference.model_validate_json(serialized)

    assert reference.model_dump() == payload
    assert json.loads(serialized) == payload
    assert restored.model_dump() == payload


def test_evidence_reference_rejects_unexpected_fields():
    with pytest.raises(ValidationError) as exc_info:
        EvidenceReference.model_validate({**VALID_REFERENCE, "unexpected": "extra"})

    (error,) = exc_info.value.errors()
    assert error["loc"] == ("unexpected",)
    assert error["type"] == "extra_forbidden"


def test_evidence_retains_existing_non_empty_string_validation():
    payload = {
        "id": " ",
        "observation": "\t",
        "source_references": [{"source_id": "LOG-001", "excerpt": "Timeout"}],
    }

    evidence = Evidence.model_validate(payload)

    assert evidence.model_dump() == payload
