import json
from copy import deepcopy
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from evaluations.runner import evaluator
from evaluations.runner.evaluator import (
    evaluate_case,
    evaluate_cases,
    summarize_check,
    summarize_evaluations,
)
from evaluations.runner.models import (
    CaseEvaluationResult,
    CaseExecutionResult,
    CheckSummary,
    EvaluationCase,
    EvaluationSummary,
)
from tests.test_evaluation_cases import VALID_CASE
from tests.test_investigation_result import COMPLETE_INVESTIGATION

PASSED = {
    "case_id": "T01",
    "http_success": True,
    "schema_valid": True,
    "request_identity_matches": True,
    "original_sources_preserved": True,
    "investigation_valid": True,
}
DEPENDENT_CHECKS = {
    "request_identity_matches": None,
    "original_sources_preserved": None,
    "investigation_valid": None,
}
CHECKS = (
    "http_success",
    "schema_valid",
    "request_identity_matches",
    "original_sources_preserved",
    "investigation_valid",
)
COUNTERS = {"passed": 1, "failed": 0, "skipped": 0}
SUMMARY = {"total_cases": 1, **{field: COUNTERS for field in CHECKS}}


@pytest.fixture
def case():
    payload = {
        "service": "checkout",
        "environment": "production",
        "logs": ["The connection pool reached capacity.", "Checkout timed out."],
    }
    return EvaluationCase.model_validate(
        {
            **VALID_CASE,
            "request_payload": payload,
            "original_request_json": json.dumps(payload),
        }
    )


@pytest.fixture
def response():
    return {
        "service": "checkout",
        "environment": "production",
        "investigation": deepcopy(COMPLETE_INVESTIGATION),
        "evidence_sources": [
            {
                "id": "LOG-001",
                "source_type": "log",
                "content": "The connection pool reached capacity.",
            },
            {"id": "LOG-002", "source_type": "log", "content": "Checkout timed out."},
        ],
    }


def make_execution(body, *, status_code=200, transport_error=None):
    return CaseExecutionResult(
        case_id="T01",
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
        latency_ms=12.5,
        status_code=status_code,
        response_body=body,
        transport_error=transport_error,
    )


def test_evaluation_result_accepts_nullable_checks():
    data = {**PASSED, **DEPENDENT_CHECKS, "schema_valid": None, "http_success": False}

    assert CaseEvaluationResult.model_validate(data).model_dump() == data


@pytest.mark.parametrize("field", tuple(PASSED))
def test_evaluation_result_requires_every_field(field):
    data = PASSED.copy()
    del data[field]

    with pytest.raises(ValidationError) as error:
        CaseEvaluationResult.model_validate(data)

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)
    assert detail["type"] == "missing"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("case_id", "  "),
        ("http_success", None),
        ("schema_valid", "invalid"),
        ("request_identity_matches", "invalid"),
        ("original_sources_preserved", "invalid"),
        ("investigation_valid", "invalid"),
        ("unexpected", True),
    ],
)
def test_evaluation_result_rejects_invalid_fields(field, value):
    with pytest.raises(ValidationError) as error:
        CaseEvaluationResult.model_validate({**PASSED, field: value})

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)


def test_evaluate_case_rejects_mismatched_ids_before_evaluation(case):
    execution = make_execution(None, status_code=None, transport_error="timeout")
    execution.case_id = "T02"

    with pytest.raises(ValueError, match="Test cases mismatch"):
        evaluate_case(case, execution)


@pytest.mark.parametrize("status", [201, 422, 502, 504])
def test_evaluate_case_skips_dependent_checks_for_non_200_status(
    case, response, status
):
    execution = make_execution(json.dumps(response).encode(), status_code=status)

    result = evaluate_case(case, execution)

    assert result.model_dump() == {
        **PASSED,
        "http_success": False,
        "schema_valid": None,
        **DEPENDENT_CHECKS,
    }


@pytest.mark.parametrize("category", ["timeout", "connection_error", "request_error"])
def test_evaluate_case_skips_dependent_checks_for_transport_failure(case, category):
    execution = make_execution(None, status_code=None, transport_error=category)

    result = evaluate_case(case, execution)

    assert result.model_dump() == {
        **PASSED,
        "http_success": False,
        "schema_valid": None,
        **DEPENDENT_CHECKS,
    }


@pytest.mark.parametrize(
    "body",
    [None, b"", b"{", b"\xff", b"{}", b'{"service":"checkout"}'],
    ids=["missing", "empty", "malformed", "invalid-utf8", "empty-object", "incomplete"],
)
def test_evaluate_case_rejects_invalid_200_body(case, body):
    result = evaluate_case(case, make_execution(body))

    assert result.model_dump() == {**PASSED, "schema_valid": False, **DEPENDENT_CHECKS}


def test_evaluate_case_passes_all_checks_without_mutation(case, response):
    execution = make_execution(json.dumps(response).encode())
    before = case.model_dump(), execution.model_dump()

    result = evaluate_case(case, execution)

    assert isinstance(result, CaseEvaluationResult)
    assert result.model_dump() == PASSED
    assert (case.model_dump(), execution.model_dump()) == before


@pytest.mark.parametrize(
    "changes",
    [
        {"service": "other"},
        {"environment": "staging"},
        {"service": "other", "environment": "staging"},
    ],
    ids=["service", "environment", "both"],
)
def test_evaluate_case_detects_identity_mismatch_independently(case, response, changes):
    execution = make_execution(json.dumps({**response, **changes}).encode())

    result = evaluate_case(case, execution)

    assert result.model_dump() == {**PASSED, "request_identity_matches": False}


@pytest.mark.parametrize(
    "change", ["missing", "additional", "reordered", "id", "content"]
)
def test_evaluate_case_compares_complete_ordered_sources(case, response, change):
    sources = response["evidence_sources"]
    if change == "missing":
        sources.pop(0)
    elif change == "additional":
        sources.append({"id": "LOG-003", "source_type": "log", "content": "Extra log"})
    elif change == "reordered":
        sources.reverse()
    elif change == "id":
        sources[0]["id"] = "LOG-999"
    else:
        sources[0]["content"] = "Modified content."

    result = evaluate_case(case, make_execution(json.dumps(response).encode()))

    # The investigation still cites LOG-001 from the original request.
    assert result.model_dump() == {**PASSED, "original_sources_preserved": False}


def test_evaluate_case_rejects_unknown_source_type_at_schema_check(case, response):
    response["evidence_sources"][0]["source_type"] = "metric"

    result = evaluate_case(case, make_execution(json.dumps(response).encode()))

    assert result.model_dump() == {**PASSED, "schema_valid": False, **DEPENDENT_CHECKS}


@pytest.mark.parametrize(
    ("collection", "field", "value"),
    [
        (
            "evidence",
            "source_references",
            [{"source_id": "LOG-999", "excerpt": "reached capacity"}],
        ),
        (
            "evidence",
            "source_references",
            [{"source_id": "LOG-001", "excerpt": "invented"}],
        ),
        ("hypotheses", "supporting_evidence_ids", ["EVID-999"]),
        ("hypotheses", "contradicting_evidence_ids", ["EVID-001"]),
        ("hypotheses", "supporting_evidence_ids", []),
        ("proposed_actions", "hypothesis_ids", ["HYP-999"]),
        ("proposed_actions", "rollback_steps", ["Undo the read-only action."]),
    ],
    ids=[
        "source",
        "excerpt",
        "evidence",
        "polarity",
        "confidence",
        "hypothesis",
        "safety",
    ],
)
def test_evaluate_case_reports_invalid_investigation_independently(
    case, response, collection, field, value
):
    response["investigation"][collection][0][field] = value

    result = evaluate_case(case, make_execution(json.dumps(response).encode()))

    assert result.model_dump() == {**PASSED, "investigation_valid": False}


@pytest.mark.parametrize("wrong_identity", [False, True])
def test_evaluate_case_cannot_validate_an_excerpt_against_tampered_sources(
    case, response, wrong_identity
):
    response["evidence_sources"][0]["content"] = "Fabricated evidence."
    response["investigation"]["evidence"][0]["source_references"][0]["excerpt"] = (
        "Fabricated evidence."
    )
    if wrong_identity:
        response["service"] = "other"
    execution = make_execution(json.dumps(response).encode())
    before = case.model_dump(), execution.model_dump()

    result = evaluate_case(case, execution)

    assert result.model_dump() == {
        **PASSED,
        "request_identity_matches": not wrong_identity,
        "original_sources_preserved": False,
        "investigation_valid": False,
    }
    assert (case.model_dump(), execution.model_dump()) == before


@pytest.mark.parametrize(
    "function", ["build_evidence_sources", "validate_investigation"]
)
def test_evaluate_case_propagates_unexpected_errors(
    case, response, monkeypatch, function
):
    failure = RuntimeError("Unexpected evaluation failure")
    monkeypatch.setattr(evaluator, function, Mock(side_effect=failure))

    with pytest.raises(RuntimeError) as error:
        evaluate_case(case, make_execution(json.dumps(response).encode()))

    assert error.value is failure


def test_evaluate_cases_accepts_empty_lists():
    assert evaluate_cases([], []) == []


def test_evaluate_cases_evaluates_single_pair(case, response):
    execution = make_execution(json.dumps(response).encode())

    assert evaluate_cases([case], [execution]) == [CaseEvaluationResult(**PASSED)]


def test_evaluate_cases_preserves_order_and_inputs_across_mixed_outcomes(
    case, response
):
    cases = [
        case.model_copy(update={"case_id": key}, deep=True)
        for key in ("T03", "T01", "T04", "T02")
    ]
    executions = [
        make_execution(None, status_code=502),
        make_execution(json.dumps(response).encode()),
        make_execution(None, status_code=None, transport_error="timeout"),
        make_execution(b"{"),
    ]
    for item, execution in zip(cases, executions, strict=True):
        execution.case_id = item.case_id
    before = deepcopy((cases, executions))

    results = evaluate_cases(cases, executions)

    assert [result.case_id for result in results] == ["T03", "T01", "T04", "T02"]
    assert [result.http_success for result in results] == [False, True, False, True]
    assert [result.schema_valid for result in results] == [None, True, None, False]
    assert results[1].model_dump() == PASSED
    for result in (results[0], results[2], results[3]):
        assert all(getattr(result, field) is None for field in DEPENDENT_CHECKS)
    assert (cases, executions) == before


@pytest.mark.parametrize(
    ("case_count", "execution_count"), [(1, 0), (0, 1), (2, 1), (1, 2)]
)
def test_evaluate_cases_rejects_unequal_counts(case, case_count, execution_count):
    cases = [case] * case_count
    executions = [make_execution(None, status_code=502)] * execution_count
    before = deepcopy((cases, executions))

    with pytest.raises(ValueError, match="Case and execution counts do not match"):
        evaluate_cases(cases, executions)

    assert (cases, executions) == before


def test_evaluate_cases_rejects_mismatched_ids_after_a_matching_pair(case):
    cases = [case, case.model_copy(update={"case_id": "T02"})]
    executions = [make_execution(None, status_code=502), make_execution(b"{}")]
    before = deepcopy((cases, executions))

    with pytest.raises(ValueError, match="Test cases mismatch"):
        evaluate_cases(cases, executions)

    assert (cases, executions) == before


@pytest.mark.parametrize("field", tuple(COUNTERS))
def test_check_summary_requires_each_counter(field):
    data = COUNTERS.copy()
    del data[field]

    with pytest.raises(ValidationError) as error:
        CheckSummary.model_validate(data)

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)
    assert detail["type"] == "missing"


@pytest.mark.parametrize("field", tuple(COUNTERS))
def test_check_summary_rejects_negative_counters(field):
    with pytest.raises(ValidationError) as error:
        CheckSummary.model_validate({**COUNTERS, field: -1})

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)
    assert detail["type"] == "greater_than_equal"


def test_check_summary_rejects_unexpected_fields():
    with pytest.raises(ValidationError) as error:
        CheckSummary.model_validate({**COUNTERS, "unexpected": 0})

    (detail,) = error.value.errors()
    assert detail["loc"] == ("unexpected",)
    assert detail["type"] == "extra_forbidden"


@pytest.mark.parametrize(
    ("values", "passed", "failed", "skipped"),
    [
        ([], 0, 0, 0),
        ([True, True], 2, 0, 0),
        ([False, False], 0, 2, 0),
        ([None, None], 0, 0, 2),
        ([False, None, True, None, False, None], 1, 2, 3),
    ],
    ids=["empty", "all-passed", "all-failed", "all-skipped", "mixed"],
)
def test_summarize_check_counts_failed_and_skipped_separately(
    values, passed, failed, skipped
):
    before = values.copy()

    summary = summarize_check(values)

    assert summary == CheckSummary(passed=passed, failed=failed, skipped=skipped)
    assert summary.passed + summary.failed + summary.skipped == len(values)
    assert values == before


@pytest.mark.parametrize("field", tuple(SUMMARY))
def test_evaluation_summary_requires_every_field(field):
    data = SUMMARY.copy()
    del data[field]

    with pytest.raises(ValidationError) as error:
        EvaluationSummary.model_validate(data)

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)
    assert detail["type"] == "missing"


@pytest.mark.parametrize("field", CHECKS)
def test_evaluation_summary_validates_each_nested_check(field):
    with pytest.raises(ValidationError) as error:
        EvaluationSummary.model_validate(
            {**SUMMARY, field: {**COUNTERS, "skipped": -1}}
        )

    (detail,) = error.value.errors()
    assert detail["loc"] == (field, "skipped")
    assert detail["type"] == "greater_than_equal"


@pytest.mark.parametrize(
    ("field", "value", "error_type"),
    [
        ("total_cases", -1, "greater_than_equal"),
        ("unexpected", 0, "extra_forbidden"),
    ],
)
def test_evaluation_summary_rejects_invalid_top_level_fields(field, value, error_type):
    with pytest.raises(ValidationError) as error:
        EvaluationSummary.model_validate({**SUMMARY, field: value})

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)
    assert detail["type"] == error_type


@pytest.mark.parametrize(
    ("overrides", "expected_counts"),
    [
        ([], [(0, 0, 0)] * 5),
        ([{}], [(1, 0, 0)] * 5),
        (
            [
                {},
                {"investigation_valid": False},
                {"original_sources_preserved": False, "investigation_valid": False},
                {
                    "request_identity_matches": False,
                    "original_sources_preserved": False,
                    "investigation_valid": False,
                },
                {"schema_valid": False, **DEPENDENT_CHECKS},
                {"http_success": False, "schema_valid": None, **DEPENDENT_CHECKS},
            ],
            [(5, 1, 0), (4, 1, 1), (3, 1, 2), (2, 2, 2), (1, 3, 2)],
        ),
    ],
    ids=["empty", "single", "independent-mixed-counts"],
)
def test_summarize_evaluations_aggregates_each_metric_and_round_trips(
    overrides, expected_counts
):
    results = [
        CaseEvaluationResult.model_validate(
            {**PASSED, **changes, "case_id": f"T{index:02d}"}
        )
        for index, changes in enumerate(overrides, 1)
    ]
    before = deepcopy(results)

    summary = summarize_evaluations(results)

    assert isinstance(summary, EvaluationSummary)
    assert summary.total_cases == len(results)
    for field, counts in zip(CHECKS, expected_counts, strict=True):
        check = getattr(summary, field)
        assert isinstance(check, CheckSummary)
        assert (check.passed, check.failed, check.skipped) == counts
        assert check.passed + check.failed + check.skipped == summary.total_cases
    serialized = summary.model_dump_json()
    assert json.loads(serialized) == summary.model_dump()
    assert EvaluationSummary.model_validate_json(serialized) == summary
    assert results == before
