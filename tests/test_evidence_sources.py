import json

import pytest
from pydantic import ValidationError

from engineering_ops_agent.schemas import EvidenceSource, EvidenceSourceType
from engineering_ops_agent.services.evidence_service import build_evidence_sources

VALID_SOURCE = {
    "id": "LOG-001",
    "source_type": "log",
    "content": "Connection timed out",
}


def test_evidence_source_serializes_to_json():
    source = EvidenceSource.model_validate(VALID_SOURCE)

    assert source.id == "LOG-001"
    assert source.source_type is EvidenceSourceType.LOG
    assert source.content == "Connection timed out"
    assert EvidenceSourceType.LOG.value == "log"
    assert json.loads(source.model_dump_json()) == VALID_SOURCE


@pytest.mark.parametrize(
    ("field", "value", "error_type"),
    [
        ("id", "", "string_too_short"),
        ("content", "", "string_too_short"),
        ("source_type", "metric", "enum"),
        ("unexpected", "extra value", "extra_forbidden"),
    ],
    ids=["empty-id", "empty-content", "unsupported-type", "unexpected-field"],
)
def test_evidence_source_rejects_invalid_fields(field, value, error_type):
    with pytest.raises(ValidationError) as exc_info:
        EvidenceSource.model_validate({**VALID_SOURCE, field: value})

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == error_type


@pytest.mark.parametrize("field", ["id", "source_type", "content"])
def test_evidence_source_requires_all_fields(field):
    payload = VALID_SOURCE.copy()
    del payload[field]

    with pytest.raises(ValidationError) as exc_info:
        EvidenceSource.model_validate(payload)

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == "missing"


def test_build_evidence_sources_preserves_log_content_order_and_input():
    original_logs = ["  Connection timed out  ", "Retry scheduled\nBackoff: 250 ms"]
    logs = original_logs.copy()

    sources = build_evidence_sources(logs)

    assert sources == [
        EvidenceSource(
            id="LOG-001", source_type=EvidenceSourceType.LOG, content=original_logs[0]
        ),
        EvidenceSource(
            id="LOG-002", source_type=EvidenceSourceType.LOG, content=original_logs[1]
        ),
    ]
    assert logs == original_logs


def test_build_evidence_sources_assigns_distinct_ids_to_duplicate_logs():
    sources = build_evidence_sources(["Connection timed out", "Connection timed out"])

    assert [source.id for source in sources] == ["LOG-001", "LOG-002"]
    assert [source.content for source in sources] == ["Connection timed out"] * 2


def test_build_evidence_sources_is_deterministic():
    logs = ["Connection timed out", "Retry scheduled"]

    assert build_evidence_sources(logs) == build_evidence_sources(logs.copy())


def test_build_evidence_sources_returns_empty_list_for_no_logs():
    assert build_evidence_sources([]) == []


def test_build_evidence_sources_formats_ids_beyond_999():
    sources = build_evidence_sources(["Connection timed out"] * 1001)

    assert len(sources) == 1001
    assert [source.id for source in sources[997:]] == [
        "LOG-998",
        "LOG-999",
        "LOG-1000",
        "LOG-1001",
    ]
