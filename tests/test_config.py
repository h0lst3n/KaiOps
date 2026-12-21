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
