from datetime import UTC, datetime
from time import perf_counter

import httpx

from evaluations.runner.models import CaseExecutionResult, EvaluationCase


async def execute_case(
    client: httpx.AsyncClient, case: EvaluationCase, url: str
) -> CaseExecutionResult:
    started_at = datetime.now(UTC)
    start = perf_counter()

    try:
        response = await client.post(
            url,
            content=case.original_request_json.encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        return CaseExecutionResult(
            case_id=case.case_id,
            started_at=started_at,
            status_code=response.status_code,
            response_body=response.content,
            transport_error=None,
            latency_ms=(perf_counter() - start) * 1000,
        )
    except httpx.RequestError as error:
        if isinstance(error, httpx.TimeoutException):
            transport_error = "timeout"
        elif isinstance(error, httpx.ConnectError):
            transport_error = "connection_error"
        else:
            transport_error = "request_error"

        return CaseExecutionResult(
            case_id=case.case_id,
            started_at=started_at,
            status_code=None,
            response_body=None,
            transport_error=transport_error,
            latency_ms=(perf_counter() - start) * 1000,
        )


async def execute_cases(
    client: httpx.AsyncClient, cases: list[EvaluationCase], url: str
) -> list[CaseExecutionResult]:
    results_list: list[CaseExecutionResult] = []
    for case in cases:
        result = await execute_case(client=client, case=case, url=url)

        results_list.append(result)

    return results_list
