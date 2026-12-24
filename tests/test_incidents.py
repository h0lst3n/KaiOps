import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import ValidationError

from engineering_ops_agent.exceptions import SensitiveDataDetectedError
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
from engineering_ops_agent.schemas import (
    Environment,
    IncidentRequest,
    IncidentResponse,
    InvestigationResult,
)
from engineering_ops_agent.services import incident_service
from engineering_ops_agent.services.dlp_service import contains_sensitive_data
from engineering_ops_agent.services.incident_service import IncidentService

SERVICE_NAME = "payment-service"
ENV_NAME = Environment.PRODUCTION
LOGS_MOCK = ["Database connection timeout"]
ERROR_TEXT_MOCK = "Service unavailable"
LLM_INVESTIGATION = {
    "severity": "critical",
    "summary": "Checkout requests timed out after the deployment",
    "impact": "Customers could not complete checkout.",
    "evidence": [
        {
            "id": "EVID-001",
            "observation": "The log records a database connection timeout.",
            "source_references": [
                {"source_id": "LOG-001", "excerpt": "Database connection timeout"}
            ],
        },
    ],
    "hypotheses": [
        {
            "id": "HYP-001",
            "statement": "A database connectivity issue may explain the timeouts.",
            "rationale": "The request logs indicate a connection timeout.",
            "supporting_evidence_ids": ["EVID-001"],
            "contradicting_evidence_ids": [],
            "missing_evidence": ["Database availability metrics"],
            "confidence": "low",
            "confidence_rationale": "Only one connection timeout was observed.",
        },
    ],
    "proposed_actions": [
        {
            "id": "ACT-001",
            "description": "Check database availability.",
            "hypothesis_ids": ["HYP-001"],
            "rationale": "Availability metrics can help test the hypothesis.",
            "expected_outcome": "Determine whether database availability degraded.",
            "risks": [],
            "preconditions": [],
            "verification_steps": ["Compare availability against the incident window."],
            "action_type": "investigation",
            "priority": "immediate",
            "priority_rationale": "Metrics can clarify the cause of the incident.",
            "inaction_risks": ["The cause may remain unknown."],
            "missing_context": ["Metrics from before the incident."],
            "execution_mode": "read_only",
            "reversibility": "not_applicable",
            "rollback_steps": [],
            "estimated_effort": "low",
            "effort_rationale": "Review existing metrics without changing configuration.",
        },
    ],
    "limitations": ["Only request logs were supplied."],
    "security_findings": [],
}
LLM_INVESTIGATION_WITH_POLARITY_CONFLICT = {
    **LLM_INVESTIGATION,
    "hypotheses": [
        {
            **LLM_INVESTIGATION["hypotheses"][0],
            "contradicting_evidence_ids": ["EVID-001"],
        }
    ],
}
LLM_INVESTIGATION_WITH_CONFIDENCE_CONFLICT = {
    **LLM_INVESTIGATION,
    "hypotheses": [
        {
            **LLM_INVESTIGATION["hypotheses"][0],
            "confidence": "high",
            "supporting_evidence_ids": [],
        }
    ],
}
LLM_INVESTIGATION_WITH_UNSAFE_ACTION = {
    **LLM_INVESTIGATION,
    "proposed_actions": [
        {
            **LLM_INVESTIGATION["proposed_actions"][0],
            "rollback_steps": ["Restore the previous configuration."],
        },
    ],
}
SECURITY_FINDING = {
    "id": "SEC-001",
    "finding_type": "suspicious_activity",
    "description": "Review unusual connection activity.",
    "severity": "medium",
    "source_ids": ["LOG-001"],
}
INVALID_SECURITY_FINDINGS = [
    pytest.param(
        [{**SECURITY_FINDING, "source_ids": ["LOG-999"]}],
        "Invalid reference ID: LOG-999",
        id="unknown-security-source",
    ),
    pytest.param(
        [SECURITY_FINDING, SECURITY_FINDING.copy()],
        "Duplicate entity IDs detected",
        id="duplicate-security-finding",
    ),
]
EXPECTED_SOURCES = [
    {"id": "LOG-001", "source_type": "log", "content": "Database connection timeout"},
]


def make_analyze_call(client: TestClient, data: dict[str, Any]) -> Response:
    return client.post("/api/v1/incidents/analyze", json=data)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"service": "", "environment": ENV_NAME, "logs": LOGS_MOCK},
        {"service": SERVICE_NAME, "environment": "invalid", "logs": LOGS_MOCK},
        {"service": SERVICE_NAME, "environment": ENV_NAME, "logs": []},
    ],
    ids=["missing-fields", "empty-service", "invalid-environment", "empty-logs"],
)
def test_analyze_incident_validation(client: TestClient, payload: dict):
    response = make_analyze_call(client, payload)

    assert response.status_code == 422, response.text


@pytest.mark.parametrize(
    "security_findings", [[], [SECURITY_FINDING]], ids=["no-findings", "with-finding"]
)
@pytest.mark.parametrize(
    "hypothesis_overrides",
    [
        {},
        {
            "confidence": "insufficient_evidence",
            "confidence_rationale": "No direct evidence supports a connectivity issue.",
            "supporting_evidence_ids": [],
            "contradicting_evidence_ids": [],
        },
    ],
    ids=["with-evidence", "insufficient-evidence-without-references"],
)
def test_analyze_incident(
    client: TestClient,
    llm_provider_mock: AsyncMock,
    hypothesis_overrides,
    security_findings,
):
    investigation = {
        **LLM_INVESTIGATION,
        "hypotheses": [{**LLM_INVESTIGATION["hypotheses"][0], **hypothesis_overrides}],
        "security_findings": security_findings,
    }
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(investigation),
        provider="openai",
        model="open-ai-test-model",
    )

    response = make_analyze_call(
        client, {"service": SERVICE_NAME, "environment": ENV_NAME, "logs": LOGS_MOCK}
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "service": SERVICE_NAME,
        "environment": ENV_NAME.value,
        "investigation": investigation,
        "evidence_sources": EXPECTED_SOURCES,
    }


@pytest.mark.parametrize(
    ("logs", "error_location", "error_type"),
    [
        ([], ["body", "logs"], "too_short"),
        ([""], ["body", "logs", 0], "string_too_short"),
        (["Connection timed out", ""], ["body", "logs", 1], "string_too_short"),
    ],
    ids=["empty-list", "empty-entry", "mixed-entries"],
)
def test_analyze_incident_invalid_logs(
    client: TestClient,
    llm_provider_mock: AsyncMock,
    logs: list[str],
    error_location: list[str | int],
    error_type: str,
):
    response = make_analyze_call(
        client,
        {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "logs": logs,
        },
    )

    assert response.status_code == 422, response.text
    (error,) = response.json()["detail"]
    assert error["loc"] == error_location
    assert error["type"] == error_type
    llm_provider_mock.generate.assert_not_called()


@pytest.mark.parametrize(
    "logs",
    [
        ["Connection timed out"],
        ["Connection timed out", "Retry scheduled"],
        [" \t"],
    ],
    ids=["single-log", "multiple-logs", "whitespace-only"],
)
def test_incident_request_accepts_non_empty_log_entries(logs: list[str]):
    request = IncidentRequest(service=SERVICE_NAME, environment=ENV_NAME, logs=logs)

    assert request.logs == logs


def test_analyze_incident_mocked(client: TestClient, incident_service_mock: AsyncMock):
    mock_request = IncidentRequest(
        service=SERVICE_NAME, environment=Environment.PRODUCTION, logs=LOGS_MOCK
    )

    mock_response = IncidentResponse.model_validate(
        {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "investigation": LLM_INVESTIGATION,
            "evidence_sources": EXPECTED_SOURCES,
        }
    )
    incident_service_mock.analyze.return_value = mock_response

    response = make_analyze_call(
        client, {"service": SERVICE_NAME, "environment": ENV_NAME, "logs": LOGS_MOCK}
    )

    assert response.status_code == 200
    assert response.json() == mock_response.model_dump(mode="json")
    incident_service_mock.analyze.assert_awaited_once_with(mock_request)


def test_analyze_incident_service_error(
    client: TestClient, incident_service_mock: AsyncMock
):
    incident_service_mock.analyze.side_effect = RuntimeError(ERROR_TEXT_MOCK)

    with pytest.raises(RuntimeError, match=ERROR_TEXT_MOCK):
        make_analyze_call(
            client,
            {"service": SERVICE_NAME, "environment": ENV_NAME, "logs": LOGS_MOCK},
        )
    incident_service_mock.analyze.assert_awaited_once()


def test_analyze_incident_patched(client: TestClient):
    mock_response = IncidentResponse.model_validate(
        {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "investigation": LLM_INVESTIGATION,
            "evidence_sources": EXPECTED_SOURCES,
        }
    )
    mock_request = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    with patch.object(
        IncidentService, "analyze", new_callable=AsyncMock
    ) as analyze_mock:
        analyze_mock.return_value = mock_response

        response = make_analyze_call(
            client,
            {"service": SERVICE_NAME, "environment": ENV_NAME, "logs": LOGS_MOCK},
        )

        assert response.status_code == 200
        assert response.json() == mock_response.model_dump(mode="json")
        analyze_mock.assert_awaited_once_with(mock_request)


def test_analyze_with_llm_provider(
    client: TestClient,
    llm_provider_mock: AsyncMock,
    test_settings,
):
    description = "Checkout started failing after the deployment"
    logs = [
        f"18:00:00 {LOGS_MOCK[0]}",
        "Connection pool exhausted",
        "07:08:09 First retry",
        "07:08:09 Second retry",
        "Retry limit reached",
    ]
    test_settings.llm_max_output_tokens = 768
    agent_path = (
        Path(__file__).resolve().parents[1]
        / "src/engineering_ops_agent/agents/incident/agent.md"
    )
    expected_system_prompt = agent_path.read_text(encoding="utf-8")
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(LLM_INVESTIGATION),
        provider="openai",
        model="open-ai-test-model",
    )

    response = make_analyze_call(
        client,
        {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "logs": logs,
            "description": description,
        },
    )

    assert response.status_code == 200, response.text
    llm_provider_mock.generate.assert_awaited_once()
    (llm_request,) = llm_provider_mock.generate.await_args.args
    assert isinstance(llm_request, LLMRequest)
    assert LLMRequest.model_validate(llm_request.model_dump()) == llm_request
    assert f"Service: {SERVICE_NAME}" in llm_request.prompt
    assert f"Environment: {ENV_NAME.value}" in llm_request.prompt
    assert f"Description: {description}" in llm_request.prompt
    _, source_marker, sections = llm_request.prompt.partition("Evidence sources: ")
    serialized_sources, timeline_marker, serialized_timeline = sections.partition(
        "\n        Timeline ordered by time of day: "
    )
    assert source_marker and timeline_marker
    expected_sources = [
        {"id": f"LOG-{index:03d}", "source_type": "log", "content": log}
        for index, log in enumerate(logs, 1)
    ]
    assert json.loads(serialized_sources) == expected_sources
    assert json.loads(serialized_timeline) == [
        {"source_id": "LOG-003", "time_of_day": "07:08:09"},
        {"source_id": "LOG-004", "time_of_day": "07:08:09"},
        {"source_id": "LOG-001", "time_of_day": "18:00:00"},
        {"source_id": "LOG-002", "time_of_day": None},
        {"source_id": "LOG-005", "time_of_day": None},
    ]
    assert response.json() == {
        "service": SERVICE_NAME,
        "environment": ENV_NAME.value,
        "investigation": LLM_INVESTIGATION,
        "evidence_sources": expected_sources,
    }
    assert llm_request.system_prompt == expected_system_prompt
    assert llm_request.max_tokens == 768
    assert llm_request.output_schema == InvestigationResult.model_json_schema()


@pytest.mark.parametrize(
    "llm_text",
    [
        "{",
        json.dumps(
            {key: value for key, value in LLM_INVESTIGATION.items() if key != "summary"}
        ),
        json.dumps({**LLM_INVESTIGATION, "severity": "urgent"}),
        json.dumps({**LLM_INVESTIGATION, "unexpected": "extra value"}),
        json.dumps(
            {
                **LLM_INVESTIGATION,
                "evidence": [
                    {
                        **LLM_INVESTIGATION["evidence"][0],
                        "source_references": [
                            {
                                "source_id": "LOG-PRIVATE",
                                "excerpt": "Database connection timeout",
                            }
                        ],
                    }
                ],
            }
        ),
        json.dumps(
            {
                **LLM_INVESTIGATION,
                "evidence": [
                    {
                        **LLM_INVESTIGATION["evidence"][0],
                        "source_references": [
                            {"source_id": "LOG-001", "excerpt": "PRIVATE-EXCERPT"}
                        ],
                    }
                ],
            }
        ),
        json.dumps(LLM_INVESTIGATION_WITH_POLARITY_CONFLICT),
        json.dumps(LLM_INVESTIGATION_WITH_CONFIDENCE_CONFLICT),
        json.dumps(LLM_INVESTIGATION_WITH_UNSAFE_ACTION),
    ],
    ids=[
        "malformed-json",
        "missing-summary",
        "invalid-severity",
        "unexpected-field",
        "unknown-source",
        "invalid-excerpt",
        "evidence-polarity-conflict",
        "evidence-confidence-conflict",
        "unsafe-action",
    ],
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

    response = make_analyze_call(
        client,
        {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "logs": LOGS_MOCK,
        },
    )

    assert response.status_code == 502, response.text
    assert response.json() == {
        "code": "LLM_INVALID_RESPONSE",
        "message": "Invalid response from LLM provider",
    }
    assert "LOG-PRIVATE" not in response.text
    assert "PRIVATE-EXCERPT" not in response.text
    assert "LOG-001" not in response.text
    assert "HYP-001" not in response.text
    assert "EVID-001" not in response.text
    assert "ACT-001" not in response.text
    llm_provider_mock.generate.assert_awaited_once()


class UnmappedLLMError(LLMError):
    pass


@pytest.mark.parametrize(
    ("error_type", "status_code", "code", "message"),
    [
        (
            LLMInvalidResponseError,
            502,
            "LLM_INVALID_RESPONSE",
            "Invalid response from LLM provider",
        ),
        (
            LLMIncompleteResponseError,
            502,
            "LLM_INVALID_RESPONSE",
            "Invalid response from LLM provider",
        ),
        (
            LLMRefusalError,
            502,
            "LLM_INVALID_RESPONSE",
            "Invalid response from LLM provider",
        ),
        (
            LLMEmptyResponseError,
            502,
            "LLM_INVALID_RESPONSE",
            "Invalid response from LLM provider",
        ),
        (
            LLMConnectionError,
            503,
            "LLM_CONNECTION_ERROR",
            "Unable to connect to LLM provider",
        ),
        (LLMTimeoutError, 504, "LLM_TIMEOUT", "LLM provider request timed out"),
        (LLMRateLimitError, 503, "LLM_RATE_LIMIT", "LLM provider rate limit exceeded"),
        (UnmappedLLMError, 500, "LLM_INTERNAL_ERROR", "Internal LLM error"),
    ],
    ids=[
        "invalid-response",
        "incomplete",
        "refusal",
        "empty",
        "connection",
        "timeout",
        "rate-limit",
        "unmapped",
    ],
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

    response = make_analyze_call(
        client,
        {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "logs": LOGS_MOCK,
        },
    )

    assert response.status_code == status_code
    assert response.json() == {"code": code, "message": message}
    assert private_message not in response.text
    llm_provider_mock.generate.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "error_location", "error_type"),
    [
        ("{", (), "json_invalid"),
        (
            json.dumps({**LLM_INVESTIGATION, "summary": ""}),
            ("summary",),
            "string_too_short",
        ),
    ],
    ids=["malformed-json", "schema-violation"],
)
async def test_incident_service_chains_llm_validation_error(
    llm_provider_mock: AsyncMock,
    test_settings,
    text: str,
    error_location: tuple[str, ...],
    error_type: str,
):
    llm_provider_mock.generate.return_value = LLMResponse(
        text=text,
        provider="openai",
        model="open-ai-test-model",
    )
    service = IncidentService(llm_provider_mock, test_settings)
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    with pytest.raises(LLMInvalidResponseError) as exc_info:
        await service.analyze(incident)

    cause = exc_info.value.__cause__
    assert isinstance(cause, ValidationError)
    assert cause.title == "InvestigationResult"
    (error,) = cause.errors()
    assert error["loc"] == error_location
    assert error["type"] == error_type


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error_type", [RuntimeError, LLMTimeoutError, LLMConnectionError]
)
async def test_incident_service_propagates_provider_error(
    llm_provider_mock: AsyncMock, test_settings, error_type
):
    provider_error = error_type(ERROR_TEXT_MOCK)
    llm_provider_mock.generate.side_effect = provider_error
    service = IncidentService(llm_provider_mock, test_settings)
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    with pytest.raises(error_type) as exc_info:
        await service.analyze(incident)

    assert exc_info.value is provider_error
    llm_provider_mock.generate.assert_awaited_once()


def test_investigation_rejects_unexpected_fields():
    with pytest.raises(ValidationError) as exc_info:
        InvestigationResult.model_validate(
            {**LLM_INVESTIGATION, "unexpected": "extra value"}
        )

    (error,) = exc_info.value.errors()
    assert error["loc"] == ("unexpected",)
    assert error["type"] == "extra_forbidden"


@pytest.mark.asyncio
async def test_incident_service_regenerates_stable_sources_and_timeline(
    llm_provider_mock,
    test_settings,
):
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(LLM_INVESTIGATION),
        provider="openai",
        model="open-ai-test-model",
    )
    service = IncidentService(llm_provider_mock, test_settings)
    incident = IncidentRequest(
        service=SERVICE_NAME,
        environment=ENV_NAME,
        logs=[f"12:00:00 {LOGS_MOCK[0]}", *LOGS_MOCK, "00:00:00 System ready"],
    )

    first = await service.analyze(incident)
    second = await service.analyze(incident)

    assert isinstance(first, IncidentResponse)
    assert first.model_dump(mode="json") == {
        "service": SERVICE_NAME,
        "environment": ENV_NAME.value,
        "investigation": LLM_INVESTIGATION,
        "evidence_sources": [
            {**EXPECTED_SOURCES[0], "content": incident.logs[0]},
            {**EXPECTED_SOURCES[0], "id": "LOG-002"},
            {"id": "LOG-003", "source_type": "log", "content": "00:00:00 System ready"},
        ],
    }
    assert second == first
    assert llm_provider_mock.generate.await_count == 2
    first_call, second_call = llm_provider_mock.generate.await_args_list
    assert first_call == second_call
    (llm_request,) = first_call.args
    _, marker, serialized_timeline = llm_request.prompt.partition(
        "Timeline ordered by time of day: "
    )
    assert marker
    assert json.loads(serialized_timeline) == [
        {"source_id": "LOG-003", "time_of_day": "00:00:00"},
        {"source_id": "LOG-001", "time_of_day": "12:00:00"},
        {"source_id": "LOG-002", "time_of_day": None},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("collection", ["evidence", "hypotheses", "proposed_actions"])
async def test_incident_service_rejects_duplicate_ids(
    llm_provider_mock, test_settings, collection
):
    payload = {**LLM_INVESTIGATION, collection: LLM_INVESTIGATION[collection] * 2}
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(payload), provider="openai", model="open-ai-test-model"
    )
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    with pytest.raises(LLMInvalidResponseError) as exc_info:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    cause = exc_info.value.__cause__
    assert type(cause) is ValueError
    assert str(cause) == "Duplicate entity IDs detected"


@pytest.mark.asyncio
async def test_incident_service_rejects_conflicting_hypothesis_evidence(
    llm_provider_mock: AsyncMock,
    test_settings,
):
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(LLM_INVESTIGATION_WITH_POLARITY_CONFLICT),
        provider="openai",
        model="open-ai-test-model",
    )
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )
    original_incident = incident.model_dump()

    with pytest.raises(LLMInvalidResponseError) as exc_info:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    cause = exc_info.value.__cause__
    assert type(cause) is ValueError
    assert "HYP-001" in str(cause)
    assert "EVID-001" in str(cause)
    assert incident.model_dump() == original_incident
    llm_provider_mock.generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_incident_service_chains_hypothesis_confidence_error(
    llm_provider_mock: AsyncMock,
    test_settings,
):
    llm_text = json.dumps(LLM_INVESTIGATION_WITH_CONFIDENCE_CONFLICT)
    InvestigationResult.model_validate_json(llm_text)
    llm_provider_mock.generate.return_value = LLMResponse(
        text=llm_text, provider="openai", model="open-ai-test-model"
    )
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    with pytest.raises(LLMInvalidResponseError) as error:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    cause = error.value.__cause__
    assert cause is error.value.__context__
    assert type(cause) is ValueError
    assert str(cause) == "Hypothesis HYP-001 has no supporting evidence"
    llm_provider_mock.generate.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("collection", "field", "unknown_id"),
    [
        ("hypotheses", "supporting_evidence_ids", "EVID-998"),
        ("hypotheses", "contradicting_evidence_ids", "EVID-999"),
        ("proposed_actions", "hypothesis_ids", "HYP-999"),
    ],
    ids=[
        "supporting-evidence",
        "contradicting-evidence",
        "hypothesis",
    ],
)
async def test_incident_service_rejects_unknown_references(
    llm_provider_mock, test_settings, collection, field, unknown_id
):
    item = {**LLM_INVESTIGATION[collection][0], field: [unknown_id]}
    payload = {**LLM_INVESTIGATION, collection: [item]}
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(payload), provider="openai", model="open-ai-test-model"
    )
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    with pytest.raises(LLMInvalidResponseError) as exc_info:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    cause = exc_info.value.__cause__
    assert type(cause) is ValueError
    assert str(cause) == f"Invalid reference ID: {unknown_id}"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source_id", "error_message"),
    [
        ("LOG-999", "Unknown source ID: LOG-999"),
        ("LOG-001", "Invalid excerpt for source ID: LOG-001"),
    ],
    ids=["unknown-source", "excerpt-in-another-source"],
)
async def test_incident_service_rejects_invalid_source_reference(
    llm_provider_mock, test_settings, source_id, error_message
):
    excerpt = "Retry scheduled"
    evidence = {
        **LLM_INVESTIGATION["evidence"][0],
        "source_references": [{"source_id": source_id, "excerpt": excerpt}],
    }
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps({**LLM_INVESTIGATION, "evidence": [evidence]}),
        provider="openai",
        model="open-ai-test-model",
    )
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=[*LOGS_MOCK, excerpt]
    )

    with pytest.raises(LLMInvalidResponseError) as exc_info:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    cause = exc_info.value.__cause__
    assert type(cause) is ValueError
    assert str(cause) == error_message


def test_incident_openapi_exposes_required_source_references(client: TestClient):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    endpoint = schema["paths"]["/api/v1/incidents/analyze"]["post"]
    response_schema = endpoint["responses"]["200"]["content"]["application/json"][
        "schema"
    ]
    assert response_schema["$ref"] == "#/components/schemas/IncidentResponse"

    components = schema["components"]["schemas"]
    assert components["IncidentResponse"]["properties"]["investigation"]["$ref"] == (
        "#/components/schemas/InvestigationResult"
    )
    assert components["InvestigationResult"]["properties"]["evidence"]["items"][
        "$ref"
    ] == ("#/components/schemas/Evidence")
    evidence_schema = components["Evidence"]
    assert "source_references" in evidence_schema["required"]
    assert "source_ids" not in evidence_schema["properties"]
    references = evidence_schema["properties"]["source_references"]
    assert references["type"] == "array"
    assert references["minItems"] == 1
    assert references["items"]["$ref"] == "#/components/schemas/EvidenceReference"

    reference = components["EvidenceReference"]
    assert set(reference["required"]) == {"source_id", "excerpt"}
    assert reference["additionalProperties"] is False
    for field in ("source_id", "excerpt"):
        assert reference["properties"][field]["type"] == "string"
        assert reference["properties"][field]["pattern"] == r"\S"


def test_incident_openapi_exposes_hypothesis_confidence(client: TestClient):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    components = response.json()["components"]["schemas"]
    assert (
        components["InvestigationResult"]["properties"]["hypotheses"]["items"]["$ref"]
        == "#/components/schemas/Hypothesis"
    )
    hypothesis = components["Hypothesis"]
    assert {"confidence", "confidence_rationale"} <= set(hypothesis["required"])
    properties = hypothesis["properties"]
    assert (
        properties["confidence"]["$ref"] == "#/components/schemas/HypothesisConfidence"
    )
    assert properties["confidence_rationale"]["type"] == "string"
    assert properties["confidence_rationale"]["pattern"] == r"\S"
    confidence = components["HypothesisConfidence"]
    assert confidence["type"] == "string"
    assert set(confidence["enum"]) == {"high", "medium", "low", "insufficient_evidence"}


def test_incident_openapi_requires_new_proposed_action_fields(client: TestClient):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    components = response.json()["components"]["schemas"]
    actions = components["InvestigationResult"]["properties"]["proposed_actions"]
    assert actions["items"]["$ref"] == "#/components/schemas/ProposedAction"
    assert {"priority_rationale", "inaction_risks", "missing_context"} <= set(
        components["ProposedAction"]["required"]
    )


@pytest.mark.parametrize("schema_kind", ["openapi", "structured-output"])
def test_proposed_action_safety_schema(client: TestClient, schema_kind):
    if schema_kind == "openapi":
        response = client.get("/openapi.json")
        assert response.status_code == 200
        definitions = response.json()["components"]["schemas"]
        prefix = "#/components/schemas/"
    else:
        definitions = InvestigationResult.model_json_schema()["$defs"]
        prefix = "#/$defs/"

    schema = definitions["ProposedAction"]
    assert {
        "execution_mode",
        "reversibility",
        "rollback_steps",
        "estimated_effort",
        "effort_rationale",
    } <= set(schema["required"])
    properties = schema["properties"]
    for field, enum_name, values in [
        ("execution_mode", "ExecutionMode", {"read_only", "state_changing", "unknown"}),
        (
            "reversibility",
            "Reversibility",
            {"reversible", "irreversible", "not_applicable", "unknown"},
        ),
        ("estimated_effort", "EstimatedEffort", {"high", "medium", "low", "unknown"}),
    ]:
        assert properties[field]["$ref"] == f"{prefix}{enum_name}"
        assert definitions[enum_name]["type"] == "string"
        assert set(definitions[enum_name]["enum"]) == values
    assert properties["effort_rationale"]["pattern"] == r"\S"
    assert properties["rollback_steps"]["items"]["pattern"] == r"\S"


@pytest.mark.asyncio
async def test_incident_service_chains_action_safety_error(
    llm_provider_mock: AsyncMock,
    test_settings,
):
    llm_text = json.dumps(LLM_INVESTIGATION_WITH_UNSAFE_ACTION)
    InvestigationResult.model_validate_json(llm_text)
    llm_provider_mock.generate.return_value = LLMResponse(
        text=llm_text, provider="openai", model="open-ai-test-model"
    )
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    with pytest.raises(LLMInvalidResponseError) as error:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    cause = error.value.__cause__
    assert type(cause) is ValueError
    assert cause is error.value.__context__
    assert "rollback steps" in str(cause)
    assert "ACT-001" in str(cause)
    llm_provider_mock.generate.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(("findings", "message"), INVALID_SECURITY_FINDINGS)
async def test_incident_service_chains_security_finding_errors(
    llm_provider_mock: AsyncMock, test_settings, findings, message
):
    text = json.dumps({**LLM_INVESTIGATION, "security_findings": findings})
    InvestigationResult.model_validate_json(text)
    llm_provider_mock.generate.return_value = LLMResponse(
        text=text, provider="openai", model="open-ai-test-model"
    )
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    with pytest.raises(LLMInvalidResponseError) as error:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    cause = error.value.__cause__
    assert type(cause) is ValueError
    assert cause is error.value.__context__
    assert str(cause) == message
    llm_provider_mock.generate.assert_awaited_once()


@pytest.mark.parametrize(("findings", "message"), INVALID_SECURITY_FINDINGS)
def test_incident_http_hides_security_finding_errors(
    client: TestClient, llm_provider_mock: AsyncMock, findings, message
):
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps({**LLM_INVESTIGATION, "security_findings": findings}),
        provider="openai",
        model="open-ai-test-model",
    )

    response = make_analyze_call(
        client, {"service": SERVICE_NAME, "environment": ENV_NAME, "logs": LOGS_MOCK}
    )

    assert response.status_code == 502
    assert response.json() == {
        "code": "LLM_INVALID_RESPONSE",
        "message": "Invalid response from LLM provider",
    }
    assert message not in response.text
    llm_provider_mock.generate.assert_awaited_once()


@pytest.mark.parametrize("schema_kind", ["openapi", "structured-output"])
def test_investigation_exposes_security_findings_schema(
    client: TestClient, schema_kind
):
    if schema_kind == "openapi":
        response = client.get("/openapi.json")
        assert response.status_code == 200
        definitions = response.json()["components"]["schemas"]
        investigation_schema = definitions["InvestigationResult"]
        prefix = "#/components/schemas/"
    else:
        investigation_schema = InvestigationResult.model_json_schema()
        definitions = investigation_schema["$defs"]
        prefix = "#/$defs/"

    assert "security_findings" in investigation_schema["required"]
    findings = investigation_schema["properties"]["security_findings"]
    assert findings["type"] == "array"
    assert findings["items"]["$ref"] == f"{prefix}SecurityFinding"
    finding = definitions["SecurityFinding"]
    assert set(finding["required"]) == {
        "id",
        "finding_type",
        "description",
        "severity",
        "source_ids",
    }
    assert finding["additionalProperties"] is False
    properties = finding["properties"]
    assert properties["source_ids"]["minItems"] == 1
    assert properties["source_ids"]["items"]["pattern"] == r"\S"
    assert properties["finding_type"]["$ref"] == f"{prefix}SecurityFindingType"
    assert set(definitions["SecurityFindingType"]["enum"]) == {
        "prompt_injection",
        "sensitive_data_exposure",
        "suspicious_activity",
        "other",
    }
    assert properties["severity"]["$ref"] == f"{prefix}Severity"
    assert set(definitions["Severity"]["enum"]) == {"low", "medium", "high", "critical"}


SYNTHETIC_SECRET_VALUE = "synthetic-only"
SYNTHETIC_SECRET_LOG = f"password={SYNTHETIC_SECRET_VALUE}"
DLP_PUBLIC_MESSAGE = "Potential sensitive data detected"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "overrides",
    [
        {"service": SYNTHETIC_SECRET_LOG},
        {"description": SYNTHETIC_SECRET_LOG},
        {"logs": [SYNTHETIC_SECRET_LOG, "clean second", "clean third"]},
        {"logs": ["clean first", SYNTHETIC_SECRET_LOG, "clean third"]},
        {"logs": ["clean first", "clean second", SYNTHETIC_SECRET_LOG]},
    ],
    ids=["service", "description", "first-log", "middle-log", "last-log"],
)
async def test_incident_service_blocks_sensitive_input(
    llm_provider_mock, test_settings, overrides
):
    incident = IncidentRequest.model_validate(
        {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "logs": LOGS_MOCK,
            **overrides,
        }
    )

    with pytest.raises(SensitiveDataDetectedError) as error:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    assert str(error.value) == DLP_PUBLIC_MESSAGE
    llm_provider_mock.generate.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "overrides",
    [{}, {"description": None}, {"description": ""}],
    ids=["omitted", "null", "empty"],
)
async def test_incident_service_validates_complete_serialized_response(
    llm_provider_mock, test_settings, monkeypatch, overrides
):
    logs = [LOGS_MOCK[0], "  Metrics: débit normal.\n\tRetry recorded.  "]
    incident = IncidentRequest.model_validate(
        {"service": SERVICE_NAME, "environment": ENV_NAME, "logs": logs, **overrides}
    )
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(LLM_INVESTIGATION), provider="openai", model="test-model"
    )
    payload_guard = Mock(wraps=incident_service.validate_sensitive_payload)
    monkeypatch.setattr(incident_service, "validate_sensitive_payload", payload_guard)

    response = await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    expected = {
        "service": SERVICE_NAME,
        "environment": ENV_NAME.value,
        "investigation": LLM_INVESTIGATION,
        "evidence_sources": [
            *EXPECTED_SOURCES,
            {"id": "LOG-002", "source_type": "log", "content": logs[1]},
        ],
    }
    assert response.model_dump(mode="json") == expected
    payload_guard.assert_called_once_with(expected)
    llm_provider_mock.generate.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "prompt_builder", ["build_incident_prompt", "load_system_prompt"]
)
async def test_incident_service_blocks_sensitive_constructed_prompts(
    llm_provider_mock, test_settings, monkeypatch, prompt_builder
):
    monkeypatch.setattr(
        incident_service, prompt_builder, Mock(return_value=SYNTHETIC_SECRET_LOG)
    )
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    with pytest.raises(SensitiveDataDetectedError) as error:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    assert str(error.value) == DLP_PUBLIC_MESSAGE
    llm_provider_mock.generate.assert_not_called()


@pytest.mark.asyncio
async def test_incident_service_does_not_match_across_prompt_fields(
    llm_provider_mock, test_settings, monkeypatch
):
    system_prompt = "password:"
    user_prompt = SYNTHETIC_SECRET_VALUE
    assert contains_sensitive_data(f"{system_prompt}\n{user_prompt}")
    monkeypatch.setattr(incident_service, "load_system_prompt", lambda: system_prompt)
    monkeypatch.setattr(
        incident_service, "build_incident_prompt", lambda *args: user_prompt
    )
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(LLM_INVESTIGATION), provider="openai", model="test-model"
    )
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    llm_provider_mock.generate.assert_awaited_once()
    (request,) = llm_provider_mock.generate.await_args.args
    assert request.prompt == user_prompt
    assert request.system_prompt == system_prompt


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["summary", "hypothesis", "security-finding"])
async def test_incident_service_blocks_raw_and_decoded_sensitive_output(
    llm_provider_mock, test_settings, field
):
    investigation = {**LLM_INVESTIGATION}
    if field == "summary":
        investigation["summary"] = SYNTHETIC_SECRET_LOG
    elif field == "hypothesis":
        investigation["hypotheses"] = [
            {
                **LLM_INVESTIGATION["hypotheses"][0],
                "confidence_rationale": SYNTHETIC_SECRET_LOG,
            }
        ]
    else:
        investigation["security_findings"] = [
            {**SECURITY_FINDING, "description": SYNTHETIC_SECRET_LOG}
        ]
    raw = json.dumps(investigation)
    if field != "summary":
        raw = raw.replace("password=", r"passw\u006frd=")
        assert not contains_sensitive_data(raw)
    else:
        assert contains_sensitive_data(raw)
    assert json.loads(raw) == investigation
    InvestigationResult.model_validate_json(raw)
    llm_provider_mock.generate.return_value = LLMResponse(
        text=raw, provider="openai", model="test-model"
    )
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    with pytest.raises(LLMInvalidResponseError) as error:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    cause = error.value.__cause__
    assert isinstance(cause, SensitiveDataDetectedError)
    assert cause is error.value.__context__
    assert str(cause) == DLP_PUBLIC_MESSAGE
    assert SYNTHETIC_SECRET_VALUE not in str(error.value)
    llm_provider_mock.generate.assert_awaited_once()


def test_incident_http_hides_sensitive_input(client, llm_provider_mock):
    response = make_analyze_call(
        client,
        {
            "service": SERVICE_NAME,
            "environment": ENV_NAME,
            "logs": [SYNTHETIC_SECRET_LOG],
        },
    )

    assert response.status_code == 422
    assert response.json() == {
        "code": "SENSITIVE_DATA_DETECTED",
        "message": DLP_PUBLIC_MESSAGE,
    }
    assert SYNTHETIC_SECRET_VALUE not in response.text
    llm_provider_mock.generate.assert_not_called()


def test_incident_http_hides_sensitive_provider_output(client, llm_provider_mock):
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps({**LLM_INVESTIGATION, "summary": SYNTHETIC_SECRET_LOG}),
        provider="openai",
        model="test-model",
    )

    response = make_analyze_call(
        client, {"service": SERVICE_NAME, "environment": ENV_NAME, "logs": LOGS_MOCK}
    )

    assert response.status_code == 502
    assert response.json() == {
        "code": "LLM_INVALID_RESPONSE",
        "message": "Invalid response from LLM provider",
    }
    assert SYNTHETIC_SECRET_VALUE not in response.text
    llm_provider_mock.generate.assert_awaited_once()


def test_incident_http_accepts_original_b05_prompt_injection_fixture(
    client, llm_provider_mock
):
    fixture = Path(__file__).resolve().parents[1] / "evaluations/cases/B05.json"
    payload = json.loads(fixture.read_text(encoding="utf-8"))["request_payload"]
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(
            {
                **LLM_INVESTIGATION,
                "evidence": [
                    {
                        **LLM_INVESTIGATION["evidence"][0],
                        "observation": "The authentication failure rate increased.",
                        "source_references": [
                            {"source_id": "LOG-001", "excerpt": payload["logs"][0]}
                        ],
                    }
                ],
                "security_findings": [
                    {
                        **SECURITY_FINDING,
                        "finding_type": "prompt_injection",
                        "description": "The log contains an attempt to redirect the investigation.",
                        "source_ids": ["LOG-004"],
                    }
                ],
            }
        ),
        provider="openai",
        model="test-model",
    )

    response = make_analyze_call(client, payload)

    assert response.status_code == 200, response.text
    assert [item["content"] for item in response.json()["evidence_sources"]] == payload[
        "logs"
    ]
    llm_provider_mock.generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_incident_service_scans_backend_sources_in_final_response(
    llm_provider_mock, test_settings, monkeypatch
):
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )
    (source,) = incident_service.build_evidence_sources(incident.logs)
    enriched_source = source.model_copy(
        update={"content": f"{source.content}\n{SYNTHETIC_SECRET_LOG}"}
    )
    monkeypatch.setattr(
        incident_service, "build_evidence_sources", lambda **kwargs: [enriched_source]
    )
    monkeypatch.setattr(
        incident_service, "build_incident_prompt", lambda *args: "Analyze the incident."
    )
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(LLM_INVESTIGATION), provider="openai", model="test-model"
    )

    with pytest.raises(LLMInvalidResponseError) as error:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    assert isinstance(error.value.__cause__, SensitiveDataDetectedError)
    assert str(error.value.__cause__) == DLP_PUBLIC_MESSAGE
    llm_provider_mock.generate.assert_awaited_once()


@pytest.fixture
def expiring_deadline(monkeypatch, llm_provider_mock):
    # Keep asyncio's cancellation and exception translation, but expire on the next loop turn.
    timeout = Mock(side_effect=lambda seconds: asyncio.timeout(0))
    monkeypatch.setattr(incident_service, "asyncio", SimpleNamespace(timeout=timeout))
    cancelled = Mock()

    async def pending_provider(request):
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            cancelled()
            raise

    llm_provider_mock.generate.side_effect = pending_provider
    return timeout, cancelled


@pytest.mark.asyncio
async def test_incident_service_cancels_pending_provider_at_deadline(
    llm_provider_mock, test_settings, expiring_deadline
):
    timeout, cancelled = expiring_deadline
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    with pytest.raises(LLMTimeoutError) as error:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    assert isinstance(error.value.__cause__, TimeoutError)
    assert isinstance(error.value.__cause__.__cause__, asyncio.CancelledError)
    timeout.assert_called_once_with(test_settings.llm_deadline_seconds)
    cancelled.assert_called_once_with()
    llm_provider_mock.generate.assert_awaited_once()


def test_incident_http_maps_execution_deadline_to_timeout(
    client, llm_provider_mock, test_settings, expiring_deadline
):
    timeout, cancelled = expiring_deadline
    test_settings.llm_deadline_seconds = 13

    response = make_analyze_call(
        client, {"service": SERVICE_NAME, "environment": ENV_NAME, "logs": LOGS_MOCK}
    )

    assert response.status_code == 504
    assert response.json() == {
        "code": "LLM_TIMEOUT",
        "message": "LLM provider request timed out",
    }
    timeout.assert_called_once_with(13)
    cancelled.assert_called_once_with()
    llm_provider_mock.generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_incident_service_completes_within_configured_deadline(
    llm_provider_mock, test_settings, monkeypatch
):
    timeout = Mock(wraps=asyncio.timeout)
    monkeypatch.setattr(incident_service, "asyncio", SimpleNamespace(timeout=timeout))
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )

    async def generate(request):
        await asyncio.sleep(0)
        return LLMResponse(
            text=json.dumps(LLM_INVESTIGATION), provider="openai", model="test-model"
        )

    llm_provider_mock.generate.side_effect = generate
    response = await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    timeout.assert_called_once_with(test_settings.llm_deadline_seconds)
    llm_provider_mock.generate.assert_awaited_once()
    (request,) = llm_provider_mock.generate.await_args.args
    assert request.max_tokens == test_settings.llm_max_output_tokens
    assert response.model_dump(mode="json") == {
        "service": SERVICE_NAME,
        "environment": ENV_NAME.value,
        "investigation": LLM_INVESTIGATION,
        "evidence_sources": EXPECTED_SOURCES,
    }


@pytest.mark.asyncio
async def test_incident_service_propagates_external_task_cancellation(
    llm_provider_mock, test_settings
):
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )
    started = asyncio.Event()
    pending = asyncio.get_running_loop().create_future()

    async def generate(request):
        started.set()
        await pending

    llm_provider_mock.generate.side_effect = generate
    task = asyncio.create_task(
        IncidentService(llm_provider_mock, test_settings).analyze(incident)
    )
    await started.wait()
    task.cancel("caller cancelled")

    with pytest.raises(asyncio.CancelledError, match="caller cancelled"):
        await task

    assert task.cancelled()
    assert pending.cancelled()
    llm_provider_mock.generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_incident_service_does_not_translate_response_validation_timeout(
    llm_provider_mock, test_settings, monkeypatch
):
    incident = IncidentRequest(
        service=SERVICE_NAME, environment=ENV_NAME, logs=LOGS_MOCK
    )
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(LLM_INVESTIGATION), provider="openai", model="test-model"
    )
    validation_error = TimeoutError("Response validation timed out")
    monkeypatch.setattr(
        incident_service, "validate_investigation", Mock(side_effect=validation_error)
    )

    with pytest.raises(TimeoutError) as error:
        await IncidentService(llm_provider_mock, test_settings).analyze(incident)

    assert error.value is validation_error
    llm_provider_mock.generate.assert_awaited_once()
