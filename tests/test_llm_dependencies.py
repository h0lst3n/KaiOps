import pytest
from fastapi import FastAPI, Request
from pydantic import SecretStr

from engineering_ops_agent.config import Settings
from engineering_ops_agent.llm.dependencies import get_llm_provider


@pytest.mark.parametrize("api_key", [None, SecretStr(""), SecretStr("  ")])
def test_get_api_key_invalid(api_key: SecretStr | None):
    settings = Settings(_env_file=None, openai_api_key=api_key)

    with pytest.raises(RuntimeError, match="There is no API key"):
        settings.get_openai_api_key()


def test_get_api_key_valid():
    settings = Settings(_env_file=None, openai_api_key=SecretStr("test-key"))

    key = settings.get_openai_api_key()

    assert isinstance(key, SecretStr)
    assert key.get_secret_value() == "test-key"


def test_get_llm_provider(llm_provider_mock):
    app = FastAPI()
    app.state.llm_provider = llm_provider_mock
    request = Request({"type": "http", "app": app})

    assert get_llm_provider(request) is llm_provider_mock
