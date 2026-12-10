import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from httpx2 import Response
from typing import Any
from unittest.mock import AsyncMock, patch

from engineering_ops_agent.schemas import (
    IncidentAnalysis,
    IncidentResponse,
    IncidentRequest,
    Severity,
    Environment
)
from engineering_ops_agent.services.incident_service import IncidentService
from engineering_ops_agent.llm.exceptions import (
    LLMConnectionError,
    LLMEmptyResponseError,
    LLMError,
    LLMIncompleteResponseError,
    LLMInvalidResponseError,
    LLMRateLimitError,
    LLMRefusalError,
    LLMTimeoutError,
)
from engineering_ops_agent.llm.schemas import LLMRequest, LLMResponse
from engineering_ops_agent.services import incident_service

SERVICE_NAME = "payment-service"
ENV_NAME = Environment.PRODUCTION
LOGS_MOCK = ["Database connection timeout"]
ERROR_TEXT_MOCK = "Service unavailable"
LLM_ANALYSIS = {
    "severity": "critical",
    "summary": "Checkout requests timed out after the deployment",
    "recommendations": ["Roll back the checkout deployment"],
}

def make_analyze_call(
        client: TestClient,
        data: dict[str, Any]
    ) -> Response:
    return client.post(
        "/api/v1/incidents/analyze",
        json=data
    )

@pytest.mark.parametrize(
    "payload",
    [
        {},
        {
            "service": "",
            "environment": ENV_NAME,
            "logs": LOGS_MOCK
        },
        {
            "service": SERVICE_NAME,
            "environment": "invalid",
            "logs": LOGS_MOCK
        },
        {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "logs": []
        },
    ],
    ids=[
        "missing-fields",
        "empty-service",
        "invalid-environment",
        "empty-logs"
    ]
)

def test_analyze_incident_validation(
        client: TestClient,
        payload: dict
):
    response = make_analyze_call(client, payload)

    assert response.status_code == 422, response.text

def test_analyze_incident(client: TestClient, llm_provider_mock: AsyncMock):
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(LLM_ANALYSIS),
        provider="openai",
        model="open-ai-test-model",
    )

    response = make_analyze_call(
        client,
        {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "logs": LOGS_MOCK
        }
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "service": SERVICE_NAME,
        "environment": ENV_NAME.value,
        **LLM_ANALYSIS,
    }

def test_analyze_incident_invalid_logs(client: TestClient):
    response = make_analyze_call(
        client,
        {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "logs": []
        }
    )

    assert response.status_code == 422

def test_analuze_incident_mocked(
    client: TestClient,
    incident_service_mock: AsyncMock
):
    mock_request = IncidentRequest(
        service=SERVICE_NAME,
        environment=Environment.PRODUCTION,
        logs=LOGS_MOCK
    )

    mock_response = IncidentResponse(
        service=SERVICE_NAME,
        environment=Environment.PRODUCTION,
        severity=Severity.CRITICAL,
        summary="mock summary",
        recommendations=[
            "Mock recommendation"
        ]
    )
    incident_service_mock.analyze.return_value = mock_response

    response = make_analyze_call(
        client,
        {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "logs": LOGS_MOCK
        }
    )

    assert response.status_code == 200
    assert response.json()["severity"] == Severity.CRITICAL
    incident_service_mock.analyze.assert_awaited_once_with(mock_request)

def test_analyze_incident_service_error(
    client: TestClient,
    incident_service_mock: AsyncMock
):
    incident_service_mock.analyze.side_effect = RuntimeError(ERROR_TEXT_MOCK)

    with pytest.raises(RuntimeError, match=ERROR_TEXT_MOCK):
        make_analyze_call(
            client,
            {
                "service": SERVICE_NAME,
                "environment": ENV_NAME,
                "logs": LOGS_MOCK
            }
        )
    incident_service_mock.analyze.assert_awaited_once()

def test_analyze_incident_patched(
        client: TestClient
):
    mock_response = IncidentResponse(
        service=SERVICE_NAME,
        environment=Environment.PRODUCTION,
        severity=Severity.CRITICAL,
        summary="mock summary",
        recommendations=[
            "Mock recommendation"
        ]
    )
    mock_request = IncidentRequest(
        service=SERVICE_NAME,
        environment=ENV_NAME,
        logs=LOGS_MOCK
    )

    with patch.object(
        IncidentService,
        "analyze",
        new_callable=AsyncMock
    ) as analyze_mock:
        analyze_mock.return_value = mock_response

        response = make_analyze_call(client, {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "logs": LOGS_MOCK
        })

        assert response.status_code == 200
        assert response.json()["severity"] == Severity.CRITICAL
        analyze_mock.assert_awaited_once_with(mock_request)

def test_analyze_with_llm_provider(
    client: TestClient,
    llm_provider_mock: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
):
    description = "Checkout started failing after the deployment"
    logs = [*LOGS_MOCK, "Connection pool exhausted"]
    max_output_tokens = 256
    monkeypatch.setattr(incident_service, "MAX_OUTPUT_TOKENS", max_output_tokens)
    agent_path = (
        Path(__file__).resolve().parents[1]
        / "src/engineering_ops_agent/agents/incident/agent.md"
    )
    expected_system_prompt = agent_path.read_text(encoding="utf-8")
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(LLM_ANALYSIS),
        provider="openai",
        model="open-ai-test-model"
    )

    response = make_analyze_call(client, {
        "service": SERVICE_NAME,
        "environment": ENV_NAME,
        "logs": logs,
        "description": description,
    })

    assert response.status_code == 200, response.text
    llm_provider_mock.generate.assert_awaited_once()
    (llm_request,) = llm_provider_mock.generate.await_args.args
    assert isinstance(llm_request, LLMRequest)
    assert LLMRequest.model_validate(llm_request.model_dump()) == llm_request
    assert f"Service: {SERVICE_NAME}" in llm_request.prompt
    assert f"Environment: {ENV_NAME.value}" in llm_request.prompt
    assert f"Description: {description}" in llm_request.prompt
    for log in logs:
        assert log in llm_request.prompt
    assert llm_request.system_prompt == expected_system_prompt
    assert llm_request.max_tokens == max_output_tokens
    assert llm_request.output_schema == IncidentAnalysis.model_json_schema()


@pytest.mark.parametrize(
    "llm_text",
    [
        "{",
        json.dumps({
            "severity": LLM_ANALYSIS["severity"],
            "recommendations": LLM_ANALYSIS["recommendations"],
        }),
        json.dumps({**LLM_ANALYSIS, "severity": "urgent"}),
        json.dumps({**LLM_ANALYSIS, "unexpected": "extra value"}),
    ],
    ids=["malformed-json", "missing-summary", "invalid-severity", "unexpected-field"],
)
def test_analyze_incident_rejects_invalid_llm_response(
    client: TestClient,
    llm_provider_mock: AsyncMock,
    llm_text: str,
):
    llm_provider_mock.generate.return_value = LLMResponse(
        text=llm_text,
        provider="openai",
        model="open-ai-test-model",
    )

    response = make_analyze_call(client, {
        "service": SERVICE_NAME,
        "environment": ENV_NAME,
        "logs": LOGS_MOCK,
    })

    assert response.status_code == 502, response.text
    assert response.json() == {
        "code": "LLM_INVALID_RESPONSE",
        "message": "Invalid response from LLM provider",
    }


class UnmappedLLMError(LLMError):
    pass


@pytest.mark.parametrize(
    ("error_type", "status_code", "code", "message"),
    [
        (LLMInvalidResponseError, 502, "LLM_INVALID_RESPONSE", "Invalid response from LLM provider"),
        (LLMIncompleteResponseError, 502, "LLM_INVALID_RESPONSE", "Invalid response from LLM provider"),
        (LLMRefusalError, 502, "LLM_INVALID_RESPONSE", "Invalid response from LLM provider"),
        (LLMEmptyResponseError, 502, "LLM_INVALID_RESPONSE", "Invalid response from LLM provider"),
        (LLMConnectionError, 503, "LLM_CONNECTION_ERROR", "Unable to connect to LLM provider"),
        (LLMTimeoutError, 504, "LLM_TIMEOUT", "LLM provider request timed out"),
        (LLMRateLimitError, 503, "LLM_RATE_LIMIT", "LLM provider rate limit exceeded"),
        (UnmappedLLMError, 500, "LLM_INTERNAL_ERROR", "Internal LLM error"),
    ],
    ids=["invalid-response", "incomplete", "refusal", "empty", "connection", "timeout", "rate-limit", "unmapped"],
)
def test_analyze_incident_maps_llm_error(
    client: TestClient,
    llm_provider_mock: AsyncMock,
    error_type: type[LLMError],
    status_code: int,
    code: str,
    message: str,
):
    private_message = "Private provider detail: synthetic-secret-token"
    llm_provider_mock.generate.side_effect = error_type(private_message)

    response = make_analyze_call(client, {
        "service": SERVICE_NAME,
        "environment": ENV_NAME,
        "logs": LOGS_MOCK,
    })

    assert response.status_code == status_code
    assert response.json() == {"code": code, "message": message}
    assert private_message not in response.text
    llm_provider_mock.generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_incident_service_chains_llm_validation_error(llm_provider_mock: AsyncMock):
    llm_provider_mock.generate.return_value = LLMResponse(
        text="{",
        provider="openai",
        model="open-ai-test-model",
    )
    service = IncidentService(llm_provider_mock)
    incident = IncidentRequest(service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK)

    with pytest.raises(LLMInvalidResponseError) as exc_info:
        await service.analyze(incident)

    cause = exc_info.value.__cause__
    assert isinstance(cause, ValidationError)
    assert cause.title == "IncidentAnalysis"
    (error,) = cause.errors()
    assert error["type"] == "json_invalid"


@pytest.mark.asyncio
async def test_incident_service_propagates_provider_error(llm_provider_mock: AsyncMock):
    provider_error = RuntimeError(ERROR_TEXT_MOCK)
    llm_provider_mock.generate.side_effect = provider_error
    service = IncidentService(llm_provider_mock)
    incident = IncidentRequest(service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK)

    with pytest.raises(RuntimeError) as exc_info:
        await service.analyze(incident)

    assert exc_info.value is provider_error


def test_incident_analysis_rejects_unexpected_fields():
    payload = {
        "severity": Severity.HIGH,
        "summary": "Database connection timeout",
        "recommendations": ["Inspect the connection pool"],
        "unexpected": "extra value",
    }

    with pytest.raises(ValidationError) as exc_info:
        IncidentAnalysis.model_validate(payload)

    (error,) = exc_info.value.errors()
    assert error["loc"] == ("unexpected",)
    assert error["type"] == "extra_forbidden"
