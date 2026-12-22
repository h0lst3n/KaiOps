import json

import pytest
from pydantic import ValidationError

from engineering_ops_agent.schemas import Hypothesis, HypothesisConfidence

VALID_HYPOTHESIS = {
    "id": "HYP-001",
    "statement": "Connection pool exhaustion contributed to checkout timeouts.",
    "rationale": "Pool saturation was recorded before the first timeout.",
    "supporting_evidence_ids": ["EVID-001"],
    "contradicting_evidence_ids": ["EVID-002"],
    "missing_evidence": ["Database connection count before the incident"],
    "confidence": "medium",
    "confidence_rationale": "The timing supports the hypothesis, with limited metrics.",
}


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"contradicting_evidence_ids": [], "missing_evidence": []},
        {"supporting_evidence_ids": []},
    ],
    ids=[
        "all-fields-populated",
        "empty-contradicting-and-missing-evidence",
        "empty-supporting-evidence",
    ],
)
def test_hypothesis_accepts_valid_payload(overrides):
    payload = {**VALID_HYPOTHESIS, **overrides}

    hypothesis = Hypothesis.model_validate(payload)

    assert hypothesis.model_dump() == payload


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("high", HypothesisConfidence.HIGH),
        ("medium", HypothesisConfidence.MEDIUM),
        ("low", HypothesisConfidence.LOW),
        ("insufficient_evidence", HypothesisConfidence.INSUFFICIENT_EVIDENCE),
    ],
)
def test_hypothesis_accepts_supported_confidence_values(value, expected):
    hypothesis = Hypothesis.model_validate({**VALID_HYPOTHESIS, "confidence": value})

    assert hypothesis.confidence is expected


def test_hypothesis_confidence_fields_round_trip_without_altering_rationale():
    rationale = "  Pool saturation precedes the timeout.\n\tMetrics  indisponibles.  "
    hypothesis = Hypothesis.model_validate(
        {
            **VALID_HYPOTHESIS,
            "confidence": "low",
            "confidence_rationale": rationale,
        }
    )

    serialized = hypothesis.model_dump_json()
    restored = Hypothesis.model_validate_json(serialized)

    assert hypothesis.confidence_rationale == rationale
    assert json.loads(serialized) == {
        **VALID_HYPOTHESIS,
        "confidence": "low",
        "confidence_rationale": rationale,
    }
    assert restored == hypothesis
    assert restored.confidence is HypothesisConfidence.LOW


@pytest.mark.parametrize(
    ("field", "value", "location", "error_type"),
    [
        ("id", "", ("id",), "string_too_short"),
        ("statement", "", ("statement",), "string_too_short"),
        ("rationale", "", ("rationale",), "string_too_short"),
        (
            "supporting_evidence_ids",
            [""],
            ("supporting_evidence_ids", 0),
            "string_too_short",
        ),
        (
            "supporting_evidence_ids",
            ["EVID-001", ""],
            ("supporting_evidence_ids", 1),
            "string_too_short",
        ),
        (
            "supporting_evidence_ids",
            [None],
            ("supporting_evidence_ids", 0),
            "string_type",
        ),
        (
            "supporting_evidence_ids",
            [1],
            ("supporting_evidence_ids", 0),
            "string_type",
        ),
        (
            "contradicting_evidence_ids",
            [""],
            ("contradicting_evidence_ids", 0),
            "string_too_short",
        ),
        ("missing_evidence", [""], ("missing_evidence", 0), "string_too_short"),
        ("confidence", "certain", ("confidence",), "enum"),
        ("confidence", None, ("confidence",), "enum"),
        ("confidence_rationale", None, ("confidence_rationale",), "string_type"),
        (
            "confidence_rationale",
            "",
            ("confidence_rationale",),
            "string_pattern_mismatch",
        ),
        (
            "confidence_rationale",
            " \t\n\u00a0",
            ("confidence_rationale",),
            "string_pattern_mismatch",
        ),
        ("unexpected", "extra value", ("unexpected",), "extra_forbidden"),
    ],
    ids=[
        "empty-id",
        "empty-statement",
        "empty-rationale",
        "empty-supporting-evidence-id",
        "mixed-empty-supporting-evidence-id",
        "null-supporting-evidence-id",
        "non-string-supporting-evidence-id",
        "empty-contradicting-evidence-id",
        "empty-missing-evidence-entry",
        "unsupported-confidence",
        "null-confidence",
        "null-confidence-rationale",
        "empty-confidence-rationale",
        "whitespace-only-confidence-rationale",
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
        "confidence",
        "confidence_rationale",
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
