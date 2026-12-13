import pytest
from pydantic import ValidationError

from engineering_ops_agent.schemas import Hypothesis

VALID_HYPOTHESIS = {
    "id": "HYP-001",
    "statement": "Connection pool exhaustion contributed to checkout timeouts.",
    "rationale": "Pool saturation was recorded before the first timeout.",
    "supporting_evidence_ids": ["EVID-001"],
    "contradicting_evidence_ids": ["EVID-002"],
    "missing_evidence": ["Database connection count before the incident"],
}


@pytest.mark.parametrize(
    "overrides",
    [{}, {"contradicting_evidence_ids": [], "missing_evidence": []}],
    ids=["all-fields-populated", "empty-contradicting-and-missing-evidence"],
)
def test_hypothesis_accepts_valid_payload(overrides):
    payload = {**VALID_HYPOTHESIS, **overrides}

    hypothesis = Hypothesis.model_validate(payload)

    assert hypothesis.model_dump() == payload


@pytest.mark.parametrize(
    ("field", "value", "location", "error_type"),
    [
        ("id", "", ("id",), "string_too_short"),
        ("statement", "", ("statement",), "string_too_short"),
        ("rationale", "", ("rationale",), "string_too_short"),
        ("supporting_evidence_ids", [], ("supporting_evidence_ids",), "too_short"),
        (
            "supporting_evidence_ids",
            [""],
            ("supporting_evidence_ids", 0),
            "string_too_short",
        ),
        (
            "contradicting_evidence_ids",
            [""],
            ("contradicting_evidence_ids", 0),
            "string_too_short",
        ),
        ("missing_evidence", [""], ("missing_evidence", 0), "string_too_short"),
        ("unexpected", "extra value", ("unexpected",), "extra_forbidden"),
    ],
    ids=[
        "empty-id",
        "empty-statement",
        "empty-rationale",
        "no-supporting-evidence",
        "empty-supporting-evidence-id",
        "empty-contradicting-evidence-id",
        "empty-missing-evidence-entry",
        "unexpected-field",
    ],
)
def test_hypothesis_rejects_invalid_fields(field, value, location, error_type):
    with pytest.raises(ValidationError) as exc_info:
        Hypothesis.model_validate({**VALID_HYPOTHESIS, field: value})

    (error,) = exc_info.value.errors()
    assert error["loc"] == location
    assert error["type"] == error_type


@pytest.mark.parametrize(
    "field",
    [
        "id",
        "statement",
        "rationale",
        "supporting_evidence_ids",
        "contradicting_evidence_ids",
        "missing_evidence",
    ],
)
def test_hypothesis_requires_all_fields(field: str):
    payload = VALID_HYPOTHESIS.copy()
    del payload[field]

    with pytest.raises(ValidationError) as exc_info:
        Hypothesis.model_validate(payload)

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == "missing"
