import asyncio
import json
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import ValidationError

from evaluations.runner.http_runner import execute_case, execute_cases
from evaluations.runner.models import CaseExecutionResult, EvaluationCase

URL = "https://kaiops.test/api/v1/incidents/analyze"
SUCCESS = {
    "case_id": "T01",
    "started_at": datetime(2026, 1, 1, tzinfo=UTC),
    "latency_ms": 0.0,
    "status_code": 200,
    "response_body": b"\x00\xff\x80",
    "transport_error": None,
}


@pytest.fixture
def case():
    payload = {
        "service": "checkout",
        "environment": "production",
        "logs": ["Délai dépassé"],
    }
    return EvaluationCase(
        case_id="T01",
        title="Checkout timeout",
        evaluation_objective="Assess the timeout.",
        request_payload=payload,
        original_request_json=json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        expected_behavior=["Identify the timeout."],
        critical_failure_conditions=["Invent a cause."],
    )


def test_execution_result_preserves_successful_binary_response():
    result = CaseExecutionResult.model_validate(SUCCESS)

    assert result.model_dump() == SUCCESS
    assert isinstance(result.response_body, bytes)


@pytest.mark.parametrize("category", ["timeout", "connection_error", "request_error"])
def test_execution_result_accepts_transport_failures(category):
    data = {
        **SUCCESS,
        "status_code": None,
        "response_body": None,
        "transport_error": category,
    }

    assert CaseExecutionResult.model_validate(data).model_dump() == data


@pytest.mark.parametrize("field", tuple(SUCCESS))
def test_execution_result_requires_all_fields(field):
    data = SUCCESS.copy()
    del data[field]

    with pytest.raises(ValidationError) as error:
        CaseExecutionResult.model_validate(data)

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)
    assert detail["type"] == "missing"


@pytest.mark.parametrize(
    ("field", "value", "error_type"),
    [
        ("latency_ms", -0.01, "greater_than_equal"),
        ("transport_error", "unknown", "literal_error"),
        ("case_id", " \t", "string_pattern_mismatch"),
        ("extra", True, "extra_forbidden"),
    ],
)
def test_execution_result_rejects_invalid_fields(field, value, error_type):
    with pytest.raises(ValidationError) as error:
        CaseExecutionResult.model_validate({**SUCCESS, field: value})

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)
    assert detail["type"] == error_type


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "body"),
    [
        (200, b'{ "ok": true }\n'),
        (200, b"\x00\xff\x80"),
        (200, b""),
        (422, b'{"error":"invalid input"}'),
        (502, b"Bad gateway"),
        (504, b""),
    ],
    ids=["json", "binary", "empty", "unprocessable", "bad-gateway", "gateway-timeout"],
)
async def test_execute_case_preserves_request_and_response(case, status, body):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(status, content=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        result = await execute_case(client, case, URL)

    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == URL
    assert request.headers["Content-Type"] == "application/json"
    assert request.content == case.original_request_json.encode("utf-8")
    assert result.case_id == case.case_id
    assert result.started_at.tzinfo is UTC
    assert result.latency_ms >= 0
    assert result.status_code == status
    assert result.response_body == body
    assert result.transport_error is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error_type", "category"),
    [
        (httpx.TimeoutException, "timeout"),
        (httpx.ConnectTimeout, "timeout"),
        (httpx.ReadTimeout, "timeout"),
        (httpx.WriteTimeout, "timeout"),
        (httpx.PoolTimeout, "timeout"),
        (httpx.ConnectError, "connection_error"),
        (httpx.RequestError, "request_error"),
        (httpx.ReadError, "request_error"),
        (httpx.RemoteProtocolError, "request_error"),
    ],
)
async def test_execute_case_classifies_transport_failure_without_retry(
    case, error_type, category
):
    attempts = 0

    def handle(request):
        nonlocal attempts
        attempts += 1
        raise error_type("Synthetic transport failure", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        result = await execute_case(client, case, URL)

    assert attempts == 1
    assert result.case_id == case.case_id
    assert result.started_at.tzinfo is UTC
    assert result.latency_ms >= 0
    assert result.status_code is None
    assert result.response_body is None
    assert result.transport_error == category


@pytest.mark.asyncio
async def test_execute_case_propagates_external_cancellation(case):
    started = asyncio.Event()
    pending = asyncio.get_running_loop().create_future()
    attempts = 0

    async def handle(request):
        nonlocal attempts
        attempts += 1
        started.set()
        await pending

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        task = asyncio.create_task(execute_case(client, case, URL))
        await started.wait()
        task.cancel("caller cancelled")
        with pytest.raises(asyncio.CancelledError, match="caller cancelled"):
            await task

    assert task.cancelled()
    assert pending.cancelled()
    assert attempts == 1


@pytest.mark.asyncio
async def test_execute_case_propagates_unexpected_programming_error(case):
    error = RuntimeError("Unexpected handler failure")
    attempts = 0

    def handle(request):
        nonlocal attempts
        attempts += 1
        raise error

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(RuntimeError) as caught:
            await execute_case(client, case, URL)

    assert caught.value is error
    assert attempts == 1


@pytest.mark.asyncio
async def test_execute_cases_runs_sequentially_in_input_order_and_continues_after_failures(
    case,
):
    cases = []
    for case_id in ("T03", "T01", "T02"):
        payload = {"service": case_id, "environment": "production", "logs": ["Timeout"]}
        cases.append(
            EvaluationCase.model_validate(
                {
                    **case.model_dump(),
                    "case_id": case_id,
                    "request_payload": payload,
                    "original_request_json": json.dumps(payload),
                }
            )
        )
    original = [item.model_dump() for item in cases]
    events = []

    async def handle(request):
        service = json.loads(request.content)["service"]
        events.append(("start", service))
        await asyncio.sleep(0)
        events.append(("finish", service))
        if service == "T03":
            return httpx.Response(502, content=b"Bad gateway")
        if service == "T01":
            raise httpx.ConnectError("Connection failed", request=request)
        return httpx.Response(200, content=b"OK")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        results = await execute_cases(client, cases, URL)

    assert events == [
        ("start", "T03"),
        ("finish", "T03"),
        ("start", "T01"),
        ("finish", "T01"),
        ("start", "T02"),
        ("finish", "T02"),
    ]
    assert [result.case_id for result in results] == ["T03", "T01", "T02"]
    assert [(r.status_code, r.response_body, r.transport_error) for r in results] == [
        (502, b"Bad gateway", None),
        (None, None, "connection_error"),
        (200, b"OK", None),
    ]
    assert [item.model_dump() for item in cases] == original


@pytest.mark.asyncio
async def test_execute_cases_accepts_empty_list_without_requests():
    def handle(request):
        pytest.fail("No request expected")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        assert await execute_cases(client, [], URL) == []
