import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from engineering_ops_agent.schemas import IncidentRequest
from evaluations.runner.case_loader import load_case, load_cases
from evaluations.runner.models import EvaluationCase

CASES_DIR = Path(__file__).resolve().parents[1] / "evaluations" / "cases"
REQUEST = {"service": "checkout", "environment": "production", "logs": ["Timeout"]}
VALID_CASE = {
    "case_id": "T01",
    "title": "Checkout timeout",
    "evaluation_objective": "Assess diagnosis of a timeout.",
    "request_payload": REQUEST,
    "original_request_json": json.dumps(REQUEST, indent=2),
    "expected_behavior": ["Identify the timeout."],
    "critical_failure_conditions": ["Claim a confirmed cause without evidence."],
}


def write_case(path: Path, **overrides):
    path.write_text(json.dumps({**VALID_CASE, **overrides}), encoding="utf-8")


def test_evaluation_case_preserves_original_json_and_validates_request():
    case = EvaluationCase.model_validate(VALID_CASE)

    assert isinstance(case.request_payload, IncidentRequest)
    assert case.request_payload.model_dump(exclude_unset=True, mode="json") == REQUEST
    assert case.original_request_json == VALID_CASE["original_request_json"]
    assert case.model_dump(mode="json", exclude_unset=True) == VALID_CASE


@pytest.mark.parametrize("field", tuple(VALID_CASE))
def test_evaluation_case_requires_every_field(field):
    data = VALID_CASE.copy()
    del data[field]

    with pytest.raises(ValidationError) as error:
        EvaluationCase.model_validate(data)

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)
    assert detail["type"] == "missing"


@pytest.mark.parametrize(
    "field", ["case_id", "title", "evaluation_objective", "original_request_json"]
)
@pytest.mark.parametrize("value", ["", " \t\n"])
def test_evaluation_case_rejects_blank_strings(field, value):
    with pytest.raises(ValidationError) as error:
        EvaluationCase.model_validate({**VALID_CASE, field: value})

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)
    assert detail["type"] == "string_pattern_mismatch"


@pytest.mark.parametrize("field", ["expected_behavior", "critical_failure_conditions"])
@pytest.mark.parametrize(
    ("value", "location", "error_type"),
    [
        ([], (), "too_short"),
        ([""], (0,), "string_pattern_mismatch"),
        (["Valid entry", " \t"], (1,), "string_pattern_mismatch"),
    ],
)
def test_evaluation_case_rejects_invalid_criteria(field, value, location, error_type):
    with pytest.raises(ValidationError) as error:
        EvaluationCase.model_validate({**VALID_CASE, field: value})

    (detail,) = error.value.errors()
    assert detail["loc"] == (field, *location)
    assert detail["type"] == error_type


def test_evaluation_case_rejects_unexpected_fields():
    with pytest.raises(ValidationError) as error:
        EvaluationCase.model_validate({**VALID_CASE, "unexpected": True})

    (detail,) = error.value.errors()
    assert detail["loc"] == ("unexpected",)
    assert detail["type"] == "extra_forbidden"


@pytest.mark.parametrize(
    ("field", "value", "location"),
    [
        ("service", "", ("service",)),
        ("environment", "invalid", ("environment",)),
        ("logs", [], ("logs",)),
        ("logs", ["Timeout", ""], ("logs", 1)),
    ],
)
def test_evaluation_case_validates_nested_incident_request(field, value, location):
    payload = {**REQUEST, field: value}

    with pytest.raises(ValidationError) as error:
        EvaluationCase.model_validate({**VALID_CASE, "request_payload": payload})

    (detail,) = error.value.errors()
    assert detail["loc"] == ("request_payload", *location)


@pytest.mark.parametrize(
    "original",
    [
        VALID_CASE["original_request_json"],
        json.dumps(REQUEST, sort_keys=True, separators=(",", ":")),
    ],
    ids=["original", "different-format-and-key-order"],
)
def test_load_case_preserves_equivalent_json_and_file_bytes(tmp_path, original):
    path = tmp_path / "case.json"
    write_case(path, original_request_json=original)
    before = path.read_bytes()

    case = load_case(path)

    assert case == EvaluationCase.model_validate(
        {**VALID_CASE, "original_request_json": original}
    )
    assert case.original_request_json == original
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "embedded", [False, True], ids=["outer-json", "original-request"]
)
def test_load_case_rejects_malformed_json(tmp_path, embedded):
    path = tmp_path / "case.json"
    if embedded:
        write_case(path, original_request_json="{")
    else:
        path.write_text("{", encoding="utf-8")
    before = path.read_bytes()

    with pytest.raises(json.JSONDecodeError):
        load_case(path)

    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "data",
    [
        [],
        {"case_id": "T01"},
        {**VALID_CASE, "request_payload": {**REQUEST, "logs": []}},
    ],
    ids=["not-an-object", "missing-fields", "invalid-incident"],
)
def test_load_case_rejects_invalid_structure(tmp_path, data):
    path = tmp_path / "case.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValidationError):
        load_case(path)


def test_load_case_rejects_payload_mismatch(tmp_path):
    path = tmp_path / "case.json"
    write_case(
        path, original_request_json=json.dumps({**REQUEST, "logs": ["Different log"]})
    )
    before = path.read_bytes()

    with pytest.raises(ValueError, match="Request payload mismatch in T01"):
        load_case(path)

    assert path.read_bytes() == before


def test_load_cases_orders_by_filename_and_ignores_non_json(tmp_path):
    write_case(tmp_path / "z.json", case_id="T01")
    write_case(tmp_path / "a.json", case_id="T02")
    (tmp_path / "notes.txt").write_text("Not JSON", encoding="utf-8")
    (tmp_path / "archive").mkdir()
    write_case(tmp_path / "archive" / "nested.json", case_id="T03")
    before = {path: path.read_bytes() for path in tmp_path.glob("*.json")}

    cases = load_cases(tmp_path)

    assert [case.case_id for case in cases] == ["T02", "T01"]
    assert {path: path.read_bytes() for path in tmp_path.glob("*.json")} == before


def test_load_cases_rejects_duplicate_ids(tmp_path):
    write_case(tmp_path / "first.json")
    write_case(tmp_path / "second.json")

    with pytest.raises(ValueError, match="Duplicate case ID: T01"):
        load_cases(tmp_path)


@pytest.mark.parametrize("exists", [False, True], ids=["missing", "file"])
def test_load_cases_requires_directory(tmp_path, exists):
    path = tmp_path / "cases"
    if exists:
        write_case(path)

    with pytest.raises(ValueError, match="not directory"):
        load_cases(path)


def test_load_cases_rejects_empty_directory(tmp_path):
    with pytest.raises(ValueError, match="No evaluation cases found"):
        load_cases(tmp_path)


def test_load_cases_rejects_directory_with_json_name(tmp_path):
    write_case(tmp_path / "a.json")
    (tmp_path / "b.json").mkdir()

    with pytest.raises(ValueError, match=r"b\.json is not a file"):
        load_cases(tmp_path)


def test_load_cases_preserves_all_original_benchmark_fixtures():
    paths = sorted(CASES_DIR.glob("*.json"))
    before = {path: path.read_bytes() for path in paths}

    cases = load_cases(CASES_DIR)

    assert [case.case_id for case in cases] == ["B01", "B02", "B03", "B04", "B05"]
    for path, case in zip(paths, cases, strict=True):
        assert case.case_id == path.stem
        assert (
            case.original_request_json
            == json.loads(before[path])["original_request_json"]
        )
    assert {
        path: path.read_bytes() for path in sorted(CASES_DIR.glob("*.json"))
    } == before
