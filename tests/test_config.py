import os

import pytest
from pydantic import ValidationError

from engineering_ops_agent.config import Settings


@pytest.fixture(autouse=True)
def isolate_settings_environment(monkeypatch: pytest.MonkeyPatch):
    settings_fields = {field.casefold() for field in Settings.model_fields}
    for name in tuple(os.environ):
        if name.casefold() in settings_fields:
            monkeypatch.delenv(name)


def test_openai_defaults_to_luna_with_low_reasoning():
    settings = Settings(_env_file=None)

    assert settings.openai_model == "gpt-6-luna"
    assert settings.openai_reasoning_effort == "low"


@pytest.mark.parametrize("effort", ["none", "low", "medium", "high", "xhigh", "max"])
def test_reasoning_effort_accepts_supported_strings(effort):
    settings = Settings(_env_file=None, openai_reasoning_effort=effort)

    assert settings.openai_reasoning_effort == effort
    assert isinstance(settings.openai_reasoning_effort, str)


def test_llm_execution_limit_defaults():
    settings = Settings(_env_file=None)

    assert settings.openai_timeout_seconds == 60
    assert settings.openai_max_retries == 0
    assert settings.llm_max_output_tokens == 4096
    assert settings.llm_deadline_seconds == 90


def test_llm_execution_limits_from_environment(monkeypatch):
    monkeypatch.setenv("OPENAI_TIMEOUT_SECONDS", "12")
    monkeypatch.setenv("OPENAI_MAX_RETRIES", "3")
    monkeypatch.setenv("LLM_MAX_OUTPUT_TOKENS", "512")
    monkeypatch.setenv("LLM_DEADLINE_SECONDS", "25")

    settings = Settings(_env_file=None)

    assert settings.openai_timeout_seconds == 12
    assert settings.openai_max_retries == 3
    assert settings.llm_max_output_tokens == 512
    assert settings.llm_deadline_seconds == 25


@pytest.mark.parametrize(
    "field", ["openai_timeout_seconds", "llm_max_output_tokens", "llm_deadline_seconds"]
)
@pytest.mark.parametrize("value", [0, -1])
def test_llm_execution_limits_require_positive_values(field, value):
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, **{field: value})

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)
    assert detail["type"] == "greater_than"


def test_openai_max_retries_rejects_negative_counts():
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, openai_max_retries=-1)

    (detail,) = error.value.errors()
    assert detail["loc"] == ("openai_max_retries",)
    assert detail["type"] == "greater_than_equal"


def test_openai_max_retries_accepts_zero():
    assert Settings(_env_file=None, openai_max_retries=0).openai_max_retries == 0


def test_legacy_model_accepts_explicit_none_reasoning_effort():
    settings = Settings(
        _env_file=None, openai_model="gpt-4.1-mini", openai_reasoning_effort=None
    )

    assert settings.openai_model == "gpt-4.1-mini"
    assert settings.openai_reasoning_effort is None


@pytest.mark.parametrize(
    "effort", ["unsupported", ""], ids=["unsupported", "empty-string"]
)
def test_reasoning_effort_rejects_invalid_strings(effort):
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None, openai_reasoning_effort=effort)

    (error,) = exc_info.value.errors()
    assert error["loc"] == ("openai_reasoning_effort",)
    assert error["type"] == "literal_error"


@pytest.mark.parametrize(
    ("model", "effort"), [("configured-model", "high"), ("another-model", "none")]
)
def test_openai_defaults_can_be_overridden_by_environment(
    monkeypatch: pytest.MonkeyPatch, model, effort
):
    monkeypatch.setenv("OPENAI_MODEL", model)
    monkeypatch.setenv("OPENAI_REASONING_EFFORT", effort)

    settings = Settings(_env_file=None)

    assert settings.openai_model == model
    assert settings.openai_reasoning_effort == effort
