import json

import pytest
from pydantic import ValidationError

from engineering_ops_agent.schemas import SecurityFinding

VALID_FINDING = {
    "id": "SEC-001",
    "finding_type": "suspicious_activity",
    "description": "Unusual activity appears in the log.",
    "severity": "medium",
    "source_ids": ["LOG-001"],
}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("finding_type", "prompt_injection"),
        ("finding_type", "sensitive_data_exposure"),
        ("finding_type", "suspicious_activity"),
        ("finding_type", "other"),
        ("severity", "low"),
        ("severity", "medium"),
        ("severity", "high"),
        ("severity", "critical"),
    ],
)
def test_security_finding_accepts_enum_values(field, value):
    data = {**VALID_FINDING, field: value}

    assert SecurityFinding.model_validate(data).model_dump(mode="json") == data


@pytest.mark.parametrize("field", tuple(VALID_FINDING))
def test_security_finding_requires_fields(field):
    data = VALID_FINDING.copy()
    del data[field]

    with pytest.raises(ValidationError) as error:
        SecurityFinding.model_validate(data)

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)
    assert detail["type"] == "missing"


@pytest.mark.parametrize("field", tuple(VALID_FINDING))
def test_security_finding_rejects_null_fields(field):
    with pytest.raises(ValidationError) as error:
        SecurityFinding.model_validate({**VALID_FINDING, field: None})

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)


@pytest.mark.parametrize(
    ("field", "value", "location", "error_type"),
    [
        ("finding_type", "invalid", ("finding_type",), "enum"),
        ("severity", "invalid", ("severity",), "enum"),
        ("id", "", ("id",), "string_pattern_mismatch"),
        ("id", " \t\n", ("id",), "string_pattern_mismatch"),
        ("description", "", ("description",), "string_pattern_mismatch"),
        ("description", " \t\n", ("description",), "string_pattern_mismatch"),
        ("source_ids", [], ("source_ids",), "too_short"),
        ("source_ids", [""], ("source_ids", 0), "string_pattern_mismatch"),
        (
            "source_ids",
            ["LOG-001", "\u00a0\t"],
            ("source_ids", 1),
            "string_pattern_mismatch",
        ),
        ("source_ids", [None], ("source_ids", 0), "string_type"),
        ("source_ids", [42], ("source_ids", 0), "string_type"),
        ("unexpected", True, ("unexpected",), "extra_forbidden"),
    ],
)
def test_security_finding_rejects_invalid_values(field, value, location, error_type):
    with pytest.raises(ValidationError) as error:
        SecurityFinding.model_validate({**VALID_FINDING, field: value})

    (detail,) = error.value.errors()
    assert detail["loc"] == location
    assert detail["type"] == error_type


def test_security_finding_round_trips_exact_values():
    data = {
        **VALID_FINDING,
        "id": " SEC-001 ",
        "description": "  Activité inhabituelle.\n\tReview the logs.  ",
        "source_ids": [" LOG-002 ", "LOG-001"],
    }
    finding = SecurityFinding.model_validate(data)
    serialized = finding.model_dump_json()

    assert json.loads(serialized) == data
    assert SecurityFinding.model_validate_json(serialized) == finding
