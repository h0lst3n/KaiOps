import json
from datetime import time

import pytest
from pydantic import ValidationError

from engineering_ops_agent.schemas import InvestigationResult, TimelineEntry

VALID_ENTRY = {"source_id": "LOG-001", "time_of_day": "12:34:56"}


@pytest.mark.parametrize(
    ("source_id", "input_time", "expected_time", "serialized_time"),
    [
        ("LOG-001", time(12, 34, 56), time(12, 34, 56), "12:34:56"),
        ("LOG-1000", "00:00:00", time(0, 0), "00:00:00"),
        ("LOG-002", "23:59:59", time(23, 59, 59), "23:59:59"),
        ("LOG-003", None, None, None),
    ],
    ids=["time-object", "midnight", "end-of-day", "explicit-null"],
)
def test_timeline_entry_validates_and_round_trips(
    source_id, input_time, expected_time, serialized_time
):
    entry = TimelineEntry.model_validate(
        {"source_id": source_id, "time_of_day": input_time}
    )

    assert entry.source_id == source_id
    assert entry.time_of_day == expected_time
    serialized = entry.model_dump_json()
    assert json.loads(serialized) == {
        "source_id": source_id,
        "time_of_day": serialized_time,
    }
    assert TimelineEntry.model_validate_json(serialized) == entry


@pytest.mark.parametrize("field", ["source_id", "time_of_day"])
def test_timeline_entry_requires_both_fields(field):
    payload = VALID_ENTRY.copy()
    del payload[field]

    with pytest.raises(ValidationError) as exc_info:
        TimelineEntry.model_validate(payload)

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == "missing"


@pytest.mark.parametrize(
    ("field", "value", "error_type"),
    [
        ("source_id", "", "string_too_short"),
        ("time_of_day", "not a time", "time_parsing"),
        ("time_of_day", "24:00:00", "time_parsing"),
        ("time_of_day", "12:60:00", "time_parsing"),
        ("time_of_day", "12:34:60", "time_parsing"),
        ("time_of_day", [], "time_type"),
        ("unexpected", "extra value", "extra_forbidden"),
    ],
    ids=[
        "empty-id",
        "invalid-time",
        "hour",
        "minute",
        "second",
        "invalid-type",
        "extra",
    ],
)
def test_timeline_entry_rejects_invalid_fields(field, value, error_type):
    with pytest.raises(ValidationError) as exc_info:
        TimelineEntry.model_validate({**VALID_ENTRY, field: value})

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == error_type


def test_timeline_entry_stays_out_of_public_and_llm_schemas(app):
    openapi = app.openapi()
    llm_schema = InvestigationResult.model_json_schema()

    assert "TimelineEntry" not in openapi["components"]["schemas"]
    assert "TimelineEntry" not in llm_schema["$defs"]
    for model in (
        openapi["components"]["schemas"]["IncidentResponse"],
        openapi["components"]["schemas"]["InvestigationResult"],
        llm_schema,
    ):
        assert "timeline" not in model["properties"]
