import json

import pytest
from pydantic import ValidationError

from engineering_ops_agent.schemas import Evidence

VALID_EVIDENCE = {
    "id": "EVID-001",
    "observation": "The connection timed out before the retry was scheduled.",
    "source_ids": ["LOG-001"],
}


@pytest.mark.parametrize(
    "source_ids",
    [["LOG-001"], ["LOG-003", "LOG-001", "LOG-002"]],
    ids=["single-source", "multiple-sources-in-input-order"],
)
def test_evidence_creates_and_serializes_with_source_ids(source_ids: list[str]):
    payload = {**VALID_EVIDENCE, "source_ids": source_ids}

    evidence = Evidence.model_validate(payload)

    assert evidence.id == payload["id"]
    assert evidence.observation == payload["observation"]
    assert evidence.source_ids == source_ids
    assert json.loads(evidence.model_dump_json()) == payload


@pytest.mark.parametrize(
    ("field", "value", "location", "error_type"),
    [
        ("id", "", ("id",), "string_too_short"),
        ("observation", "", ("observation",), "string_too_short"),
        ("source_ids", [], ("source_ids",), "too_short"),
        ("source_ids", [""], ("source_ids", 0), "string_too_short"),
        ("source_ids", ["LOG-001", ""], ("source_ids", 1), "string_too_short"),
        ("unexpected", "extra value", ("unexpected",), "extra_forbidden"),
    ],
    ids=[
        "empty-id",
        "empty-observation",
        "no-source-ids",
        "empty-source-id",
        "mixed-source-ids",
        "unexpected-field",
    ],
)
def test_evidence_rejects_invalid_fields(field, value, location, error_type):
    with pytest.raises(ValidationError) as exc_info:
        Evidence.model_validate({**VALID_EVIDENCE, field: value})

    (error,) = exc_info.value.errors()
    assert error["loc"] == location
    assert error["type"] == error_type


@pytest.mark.parametrize("field", ["id", "observation", "source_ids"])
def test_evidence_requires_all_fields(field: str):
    payload = VALID_EVIDENCE.copy()
    del payload[field]

    with pytest.raises(ValidationError) as exc_info:
        Evidence.model_validate(payload)

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == "missing"
