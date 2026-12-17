import json

import pytest
from pydantic import ValidationError

from engineering_ops_agent.schemas import Evidence, EvidenceReference

VALID_EVIDENCE = {
    "id": "EVID-001",
    "observation": "The connection timed out before the retry was scheduled.",
    "source_references": [{"source_id": "LOG-001", "excerpt": "Connection timed out"}],
}


@pytest.mark.parametrize(
    "source_ids",
    [["LOG-001"], ["LOG-003", "LOG-001", "LOG-002"]],
    ids=["single-source", "multiple-sources-in-input-order"],
)
def test_evidence_creates_and_serializes_with_source_references(source_ids: list[str]):
    references = [
        {"source_id": source_id, "excerpt": f"Excerpt from {source_id}"}
        for source_id in source_ids
    ]
    payload = {**VALID_EVIDENCE, "source_references": references}

    evidence = Evidence.model_validate(payload)

    assert evidence.id == payload["id"]
    assert evidence.observation == payload["observation"]
    assert all(
        isinstance(reference, EvidenceReference)
        for reference in evidence.source_references
    )
    assert json.loads(evidence.model_dump_json()) == payload


@pytest.mark.parametrize(
    ("field", "value", "location", "error_type"),
    [
        ("id", "", ("id",), "string_too_short"),
        ("observation", "", ("observation",), "string_too_short"),
        ("source_references", [], ("source_references",), "too_short"),
        ("source_references", ["LOG-001"], ("source_references", 0), "model_type"),
        (
            "source_references",
            [{"excerpt": "Timeout"}],
            ("source_references", 0, "source_id"),
            "missing",
        ),
        (
            "source_references",
            [{"source_id": "LOG-001"}],
            ("source_references", 0, "excerpt"),
            "missing",
        ),
        (
            "source_references",
            [
                VALID_EVIDENCE["source_references"][0],
                {"source_id": "LOG-002", "excerpt": " "},
            ],
            ("source_references", 1, "excerpt"),
            "string_pattern_mismatch",
        ),
        ("source_ids", ["LOG-001"], ("source_ids",), "extra_forbidden"),
        ("unexpected", "extra value", ("unexpected",), "extra_forbidden"),
    ],
    ids=[
        "empty-id",
        "empty-observation",
        "no-references",
        "string-reference",
        "missing-source-id",
        "missing-excerpt",
        "mixed-valid-and-blank-excerpts",
        "legacy-source-ids",
        "unexpected-field",
    ],
)
def test_evidence_rejects_invalid_fields(field, value, location, error_type):
    with pytest.raises(ValidationError) as exc_info:
        Evidence.model_validate({**VALID_EVIDENCE, field: value})

    (error,) = exc_info.value.errors()
    assert error["loc"] == location
    assert error["type"] == error_type


@pytest.mark.parametrize("field", ["id", "observation", "source_references"])
def test_evidence_requires_all_fields(field: str):
    payload = VALID_EVIDENCE.copy()
    del payload[field]

    with pytest.raises(ValidationError) as exc_info:
        Evidence.model_validate(payload)

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == "missing"
