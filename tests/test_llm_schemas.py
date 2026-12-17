import pytest
from pydantic import ValidationError

from engineering_ops_agent.llm.schemas import LLMRequest, LLMResponse

VALID_RESPONSE = {"text": "Result", "provider": "openai", "model": "test-model"}


@pytest.mark.parametrize(
    "usage",
    [
        {},
        {"input_tokens": None, "output_tokens": None},
        {"input_tokens": 0, "output_tokens": 0},
    ],
    ids=["omitted", "null", "zero"],
)
def test_llm_response_preserves_optional_token_counts(usage):
    response = LLMResponse.model_validate({**VALID_RESPONSE, **usage})

    assert response.model_dump(mode="json") == {
        **VALID_RESPONSE,
        "input_tokens": None,
        "output_tokens": None,
        **usage,
    }


@pytest.mark.parametrize("field", ["input_tokens", "output_tokens"])
def test_llm_response_rejects_negative_token_counts(field):
    with pytest.raises(ValidationError) as exc_info:
        LLMResponse.model_validate({**VALID_RESPONSE, field: -1})

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == "greater_than_equal"


def test_llm_request_preserves_whitespace_only_prompt_and_defaults():
    request = LLMRequest.model_validate({"prompt": " \t\n"})

    assert request.model_dump() == {
        "prompt": " \t\n",
        "system_prompt": None,
        "temperature": 0.2,
        "max_tokens": 1024,
        "output_schema": None,
    }
