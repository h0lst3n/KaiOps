import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from engineering_ops_agent import lifespan as lifespan_module
from engineering_ops_agent.llm.schemas import LLMResponse


@pytest.mark.parametrize(
    ("model", "reasoning_effort"),
    [
        ("gpt-4.1-mini", None),
        ("gpt-6-luna", "none"),
        ("gpt-6-luna", "low"),
        ("test-model", "high"),
    ],
    ids=["legacy", "literal-none", "luna-low", "custom-model"],
)
def test_lifespan_reuses_provider_and_closes_sdk_client(
    app,
    sdk_client_factory,
    llm_provider_mock,
    monkeypatch,
    test_settings,
    model,
    reasoning_effort,
):
    test_settings.openai_model = model
    test_settings.openai_reasoning_effort = reasoning_effort
    provider_factory = MagicMock(return_value=llm_provider_mock)
    monkeypatch.setattr(lifespan_module, "OpenAIProvider", provider_factory)
    sdk_client = sdk_client_factory.return_value
    llm_provider_mock.generate.return_value = LLMResponse(
        text=json.dumps(
            {
                "severity": "low",
                "summary": "Transient failure",
                "impact": "Checkout was briefly unavailable.",
                "evidence": [],
                "hypotheses": [],
                "proposed_actions": [],
                "limitations": [],
                "security_findings": [],
            }
        ),
        provider="openai",
        model="test-model",
    )
    payload = {"service": "checkout", "environment": "production", "logs": ["Timeout"]}

    with TestClient(app) as client:
        for _ in range(2):
            response = client.post("/api/v1/incidents/analyze", json=payload)
            assert response.status_code == 200, response.text
            assert app.state.llm_provider is llm_provider_mock

        sdk_client_factory.assert_called_once_with(
            api_key="test-key", timeout=17, max_retries=2
        )
        provider_factory.assert_called_once_with(
            client=sdk_client, model=model, reasoning_effort=reasoning_effort
        )
        assert llm_provider_mock.generate.await_count == 2
        sdk_client.close.assert_not_awaited()

    sdk_client.close.assert_awaited_once_with()


def test_lifespan_closes_sdk_client_if_provider_initialization_fails(
    app, sdk_client_factory, monkeypatch
):
    error = RuntimeError("Provider initialization failed")
    provider_factory = MagicMock(side_effect=error)
    monkeypatch.setattr(lifespan_module, "OpenAIProvider", provider_factory)
    sdk_client = sdk_client_factory.return_value

    with pytest.raises(RuntimeError) as exc_info, TestClient(app):
        pytest.fail("Startup unexpectedly succeeded")

    assert exc_info.value is error
    sdk_client_factory.assert_called_once_with(
        api_key="test-key", timeout=17, max_retries=2
    )
    provider_factory.assert_called_once_with(
        client=sdk_client, model="test-model", reasoning_effort=None
    )
    sdk_client.close.assert_awaited_once_with()


def test_lifespan_requires_api_key_before_creating_sdk_client(
    app, test_settings, sdk_client_factory, monkeypatch
):
    test_settings.openai_api_key = None
    provider_factory = MagicMock()
    monkeypatch.setattr(lifespan_module, "OpenAIProvider", provider_factory)

    with pytest.raises(RuntimeError, match="There is no API key"), TestClient(app):
        pytest.fail("Startup unexpectedly succeeded")

    sdk_client_factory.assert_not_called()
    provider_factory.assert_not_called()
