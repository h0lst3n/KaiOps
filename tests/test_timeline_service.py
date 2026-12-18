from datetime import time

import pytest

from engineering_ops_agent.schemas import (
    EvidenceSource,
    EvidenceSourceType,
    TimelineEntry,
)
from engineering_ops_agent.services.timeline_service import (
    build_timeline,
    extract_log_time,
    sort_timeline_by_time_of_day,
)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param("07:08:09", time(7, 8, 9), id="standalone"),
        pytest.param("00:00:00", time(0, 0), id="midnight"),
        pytest.param("23:59:59", time(23, 59, 59), id="end-of-day"),
        pytest.param(
            "12:34:56 ERROR Connection timed out", time(12, 34, 56), id="log-content"
        ),
        pytest.param(
            "  \t07:08:09  INFO Ready", time(7, 8, 9), id="leading-whitespace"
        ),
        pytest.param("07:08:09\tINFO Ready", time(7, 8, 9), id="tab-separator"),
        pytest.param("07:08:09\nINFO Ready", time(7, 8, 9), id="newline-separator"),
        pytest.param("07:08:09 \t", time(7, 8, 9), id="trailing-whitespace"),
    ],
)
def test_extract_log_time_returns_valid_time(content: str, expected: time):
    extracted = extract_log_time(content)

    assert isinstance(extracted, time)
    assert extracted == expected


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("", id="empty"),
        pytest.param(" \t\n", id="whitespace-only"),
        pytest.param("ERROR Connection timed out", id="missing-time"),
        pytest.param("ERROR at 12:34:56", id="time-later-in-log"),
        pytest.param("24:00:00 ERROR Invalid hour", id="invalid-hour"),
        pytest.param("12:60:00 ERROR Invalid minute", id="invalid-minute"),
        pytest.param("12:34:60 ERROR Invalid second", id="invalid-second"),
        pytest.param("12:34:56.123 ERROR Fractional seconds", id="fractional-seconds"),
        pytest.param("12:34:56+01:00 ERROR Timezone offset", id="timezone-offset"),
        pytest.param("12:34:56Z ERROR UTC suffix", id="utc-suffix"),
        pytest.param("123456 ERROR Compact time", id="compact-time"),
        pytest.param("12:34 ERROR Missing seconds", id="missing-seconds"),
        pytest.param("7:08:09 ERROR Unpadded hour", id="unpadded-hour"),
        pytest.param("2026-12-17T12:34:56 ERROR ISO datetime", id="iso-datetime"),
        pytest.param("2026-12-17 12:34:56 ERROR Full datetime", id="spaced-datetime"),
    ],
)
def test_extract_log_time_returns_none_for_invalid_or_unsupported_input(content: str):
    assert extract_log_time(content) is None


def test_build_timeline_preserves_single_source_id():
    source = EvidenceSource(
        id=" LOG-α-007 ",
        source_type=EvidenceSourceType.LOG,
        content="07:08:09 INFO Ready",
    )

    assert build_timeline([source]) == [
        TimelineEntry(source_id=" LOG-α-007 ", time_of_day=time(7, 8, 9))
    ]


def test_build_timeline_preserves_order_and_untimed_sources():
    sources = [
        EvidenceSource(
            id="LOG-003", source_type="log", content="18:00:00 INFO Started"
        ),
        EvidenceSource(id="LOG-001", source_type="log", content="ERROR Missing time"),
        EvidenceSource(id="LOG-004", source_type="log", content="07:08:09 INFO Ready"),
        EvidenceSource(
            id="LOG-002", source_type="log", content="24:00:00 ERROR Invalid"
        ),
        EvidenceSource(
            id="LOG-005", source_type="log", content="07:08:09 INFO Retried"
        ),
    ]
    original_models = sources.copy()
    original_values = [source.model_dump() for source in sources]

    timeline = build_timeline(sources)

    assert timeline == [
        TimelineEntry(source_id="LOG-003", time_of_day=time(18, 0)),
        TimelineEntry(source_id="LOG-001", time_of_day=None),
        TimelineEntry(source_id="LOG-004", time_of_day=time(7, 8, 9)),
        TimelineEntry(source_id="LOG-002", time_of_day=None),
        TimelineEntry(source_id="LOG-005", time_of_day=time(7, 8, 9)),
    ]
    assert [source.model_dump() for source in sources] == original_values
    assert all(
        source is original
        for source, original in zip(sources, original_models, strict=True)
    )


def test_build_timeline_returns_empty_list_for_no_sources():
    assert build_timeline([]) == []


def test_sort_timeline_by_time_of_day_is_stable_and_preserves_input():
    entries = [
        TimelineEntry(source_id="LOG-006", time_of_day=None),
        TimelineEntry(source_id="LOG-005", time_of_day=time(23, 59, 59)),
        TimelineEntry(source_id="LOG-004", time_of_day=time(12, 30)),
        TimelineEntry(source_id="LOG-001", time_of_day=time(0, 0)),
        TimelineEntry(source_id="LOG-003", time_of_day=None),
        TimelineEntry(source_id="LOG-002", time_of_day=time(12, 30)),
    ]
    original_entries = entries.copy()
    original_values = [entry.model_dump() for entry in entries]

    ordered = sort_timeline_by_time_of_day(entries)

    assert [(entry.source_id, entry.time_of_day) for entry in ordered] == [
        ("LOG-001", time(0, 0)),
        ("LOG-004", time(12, 30)),
        ("LOG-002", time(12, 30)),
        ("LOG-005", time(23, 59, 59)),
        ("LOG-006", None),
        ("LOG-003", None),
    ]
    assert [entry.model_dump() for entry in entries] == original_values
    assert all(
        entry is original
        for entry, original in zip(entries, original_entries, strict=True)
    )


@pytest.mark.parametrize(
    "values",
    [[], [("LOG-007", time(9, 15))], [("LOG-003", None), ("LOG-001", None)]],
    ids=["empty", "single-entry", "all-untimed"],
)
def test_sort_timeline_by_time_of_day_preserves_empty_or_ordered_input(values):
    entries = [
        TimelineEntry(source_id=source_id, time_of_day=timestamp)
        for source_id, timestamp in values
    ]

    ordered = sort_timeline_by_time_of_day(entries)

    assert [(entry.source_id, entry.time_of_day) for entry in ordered] == values
    assert [(entry.source_id, entry.time_of_day) for entry in entries] == values
