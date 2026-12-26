from pydantic import ValidationError

from engineering_ops_agent.schemas import IncidentResponse
from engineering_ops_agent.services.evidence_service import build_evidence_sources
from engineering_ops_agent.services.investigation_validator import (
    validate_investigation,
)
from evaluations.runner.models import (
    CaseEvaluationResult,
    CaseExecutionResult,
    CheckSummary,
    EvaluationCase,
    EvaluationSummary,
)


def evaluate_case(
    case: EvaluationCase, execution: CaseExecutionResult
) -> CaseEvaluationResult:
    if case.case_id != execution.case_id:
        raise ValueError("Test cases mismatch")

    schema_valid: bool | None = None
    request_identity_matches: bool | None = None
    http_success: bool = (
        execution.status_code == 200 and execution.transport_error is None
    )
    original_sources_preserved: bool | None = None
    investigation_valid: bool | None = None

    if http_success:
        if execution.response_body is not None:
            try:
                response = IncidentResponse.model_validate_json(execution.response_body)
            except ValidationError:
                schema_valid = False
            else:
                schema_valid = True
                request_identity_matches = (
                    case.request_payload.service == response.service
                    and case.request_payload.environment == response.environment
                )
                expected_sources = build_evidence_sources(
                    logs=case.request_payload.logs
                )
                original_sources_preserved = (
                    expected_sources == response.evidence_sources
                )

                try:
                    validate_investigation(
                        investigation=response.investigation,
                        evidence_sources=expected_sources,
                    )
                except ValueError:
                    investigation_valid = False
                else:
                    investigation_valid = True
        else:
            schema_valid = False

    return CaseEvaluationResult(
        case_id=execution.case_id,
        http_success=http_success,
        schema_valid=schema_valid,
        request_identity_matches=request_identity_matches,
        original_sources_preserved=original_sources_preserved,
        investigation_valid=investigation_valid,
    )


def evaluate_cases(
    cases: list[EvaluationCase],
    executions: list[CaseExecutionResult],
) -> list[CaseEvaluationResult]:
    if len(cases) != len(executions):
        raise ValueError("Case and execution counts do not match")

    evaluation_results: list[CaseEvaluationResult] = []

    for case, execution in zip(cases, executions):
        evaluation_results.append(evaluate_case(case, execution))

    return evaluation_results


def summarize_check(values: list[bool | None]) -> CheckSummary:
    summary = CheckSummary(passed=0, failed=0, skipped=0)

    for value in values:
        if value is True:
            summary.passed += 1
        elif value is False:
            summary.failed += 1
        else:
            summary.skipped += 1

    return summary


def summarize_evaluations(results: list[CaseEvaluationResult]) -> EvaluationSummary:

    summary = {
        "total_cases": len(results),
        "http_success": summarize_check([result.http_success for result in results]),
        "schema_valid": summarize_check([result.schema_valid for result in results]),
        "request_identity_matches": summarize_check(
            [result.request_identity_matches for result in results]
        ),
        "original_sources_preserved": summarize_check(
            [result.original_sources_preserved for result in results]
        ),
        "investigation_valid": summarize_check(
            [result.investigation_valid for result in results]
        ),
    }

    return EvaluationSummary(**summary)
