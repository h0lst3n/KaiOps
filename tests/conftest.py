from collections.abc import Generator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openai import AsyncOpenAI

from engineering_ops_agent import lifespan as lifespan_module
from engineering_ops_agent.config import Settings, get_settings
from engineering_ops_agent.llm.protocols import LLMProvider
from engineering_ops_agent.services.incident_service import IncidentService


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        _env_file=None,
        openai_api_key="test-key",
        openai_model="test-model",
        openai_reasoning_effort=None,
        openai_timeout_seconds=17,
        openai_max_retries=2,
        llm_max_output_tokens=256,
        llm_deadline_seconds=7,
    )


@pytest.fixture
def app(test_settings: Settings, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    # main reads settings at import time, before the lifespan runs.
    with patch("engineering_ops_agent.config.get_settings", return_value=test_settings):
        from engineering_ops_agent.main import app

    monkeypatch.setattr(lifespan_module, "get_settings", lambda: test_settings)
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: test_settings)
    return app


@pytest.fixture
def sdk_client_factory(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    sdk_client = MagicMock(spec=AsyncOpenAI)
    sdk_client.close = AsyncMock()
    factory = MagicMock(return_value=sdk_client)
    monkeypatch.setattr(lifespan_module, "AsyncOpenAI", factory)
    return factory


@pytest.fixture
def incident_service_mock(app: FastAPI) -> Generator[AsyncMock, None, None]:
    mock = AsyncMock(spec=IncidentService)
    app.dependency_overrides[IncidentService] = lambda: mock

    try:
        yield mock
    finally:
        app.dependency_overrides.pop(IncidentService, None)


@pytest.fixture
def llm_provider_mock() -> AsyncMock:
    return AsyncMock(spec=LLMProvider)


@pytest.fixture
def client(
    app: FastAPI,
    sdk_client_factory: MagicMock,
    llm_provider_mock: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[TestClient, None, None]:
    monkeypatch.setattr(
        lifespan_module, "OpenAIProvider", lambda **kwargs: llm_provider_mock
    )
    with TestClient(app) as client:
        yield client
