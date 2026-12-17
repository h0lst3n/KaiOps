from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx2 import Request, Response
from openai import APIConnectionError, APITimeoutError, AsyncOpenAI, RateLimitError

from engineering_ops_agent.llm.exceptions import (
    LLMConnectionError,
    LLMEmptyResponseError,
    LLMIncompleteResponseError,
    LLMInvalidResponseError,
    LLMRateLimitError,
    LLMRefusalError,
    LLMTimeoutError,
)
from engineering_ops_agent.llm.providers.openai_provider import OpenAIProvider
from engineering_ops_agent.llm.schemas import LLMRequest, LLMResponse

TEXT_MESSAGE = SimpleNamespace(
    type="message",
    content=[SimpleNamespace(type="output_text", text="Database connection failed")],
)
REFUSAL_MESSAGE = SimpleNamespace(
    type="message",
    content=[SimpleNamespace(type="refusal", refusal="I can't fulfill this request.")],
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("output_schema", "expected_format"),
    [
        (None, {"type": "text"}),
        (
            {
                "type": "object",
                "properties": {"summary": {"type": "string"}},
                "required": ["summary"],
                "additionalProperties": False,
            },
            {"type": "json_schema", "name": "structured_response", "strict": True},
        ),
    ],
    ids=["plain-text", "structured-output"],
)
async def test_generate(output_schema, expected_format):
    client = MagicMock(spec=AsyncOpenAI)
    client.responses.create = AsyncMock()

    provider = OpenAIProvider(client=client, model="test-model")
    mock_response = SimpleNamespace(
        status="completed",
        output=[TEXT_MESSAGE],
        output_text="Database connection failed",
        model="test-model",
        usage=SimpleNamespace(input_tokens=100, output_tokens=50),
    )
    client.responses.create.return_value = mock_response

    mock_llm_request = LLMRequest(
        prompt="test prompt text",
        system_prompt="system prompt text",
        temperature=0.4,
        max_tokens=100,
        output_schema=output_schema,
    )
    if output_schema is not None:
        expected_format = {**expected_format, "schema": output_schema}

    llm_response: LLMResponse = await provider.generate(mock_llm_request)

    client.responses.create.assert_awaited_once_with(
        text={"format": expected_format},
        model="test-model",
        input=mock_llm_request.prompt,
        instructions=mock_llm_request.system_prompt,
        temperature=mock_llm_request.temperature,
        max_output_tokens=mock_llm_request.max_tokens,
        store=False,
    )

    assert llm_response.text == mock_response.output_text
    assert llm_response.model == mock_response.model
    assert llm_response.provider == "openai"
    assert llm_response.input_tokens == mock_response.usage.input_tokens
    assert llm_response.output_tokens == mock_response.usage.output_tokens


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "output", "output_text", "expected_error"),
    [
        pytest.param(
            "incomplete",
            [TEXT_MESSAGE],
            "Partial text",
            LLMIncompleteResponseError,
            id="incomplete-with-text",
        ),
        pytest.param("failed", [], "", LLMInvalidResponseError, id="failed"),
        pytest.param("cancelled", [], "", LLMInvalidResponseError, id="cancelled"),
        pytest.param("queued", [], "", LLMInvalidResponseError, id="queued"),
        pytest.param("in_progress", [], "", LLMInvalidResponseError, id="in-progress"),
        pytest.param(None, [], "", LLMInvalidResponseError, id="missing-status"),
        pytest.param(
            "completed",
            [REFUSAL_MESSAGE],
            "",
            LLMRefusalError,
            id="refusal-before-empty",
        ),
        pytest.param(
            "completed",
            [TEXT_MESSAGE, REFUSAL_MESSAGE],
            TEXT_MESSAGE.content[0].text,
            LLMRefusalError,
            id="refusal-in-subsequent-message",
        ),
        pytest.param("completed", [], "", LLMEmptyResponseError, id="empty"),
        pytest.param(
            "completed", [], " \t\n", LLMEmptyResponseError, id="whitespace-only"
        ),
    ],
)
async def test_generate_rejects_invalid_response(
    status, output, output_text, expected_error
):
    client = MagicMock(spec=AsyncOpenAI)
    client.responses.create = AsyncMock(
        return_value=SimpleNamespace(
            status=status,
            output=output,
            output_text=output_text,
            model="test-model",
            usage=None,
        )
    )
    provider = OpenAIProvider(client=client, model="test-model")

    with pytest.raises(expected_error) as exc_info:
        await provider.generate(LLMRequest(prompt="Analyze the incident"))

    assert type(exc_info.value) is expected_error


@pytest.mark.asyncio
async def test_generate_skips_non_message_output_and_accepts_missing_usage():
    client = MagicMock(spec=AsyncOpenAI)
    client.responses.create = AsyncMock(
        return_value=SimpleNamespace(
            status="completed",
            output=[SimpleNamespace(type="reasoning", summary=[]), TEXT_MESSAGE],
            output_text=TEXT_MESSAGE.content[0].text,
            model="test-model",
            usage=None,
        )
    )
    provider = OpenAIProvider(client=client, model="test-model")

    response = await provider.generate(LLMRequest(prompt="Analyze the incident"))

    assert response == LLMResponse(
        text=TEXT_MESSAGE.content[0].text,
        provider="openai",
        model="test-model",
        input_tokens=None,
        output_tokens=None,
    )


SDK_REQUEST = Request("POST", "https://api.openai.com/v1/responses")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "output_schema", [None, {"type": "object"}], ids=["plain-text", "structured-output"]
)
@pytest.mark.parametrize(
    ("sdk_error", "expected_error"),
    [
        (APITimeoutError(request=SDK_REQUEST), LLMTimeoutError),
        (APIConnectionError(request=SDK_REQUEST), LLMConnectionError),
        (
            RateLimitError(
                "Rate limit exceeded",
                response=Response(429, request=SDK_REQUEST),
                body=None,
            ),
            LLMRateLimitError,
        ),
    ],
    ids=["timeout-before-connection", "connection", "rate-limit"],
)
async def test_generate_translates_sdk_error(sdk_error, expected_error, output_schema):
    client = MagicMock(spec=AsyncOpenAI)
    client.responses.create = AsyncMock(side_effect=sdk_error)
    provider = OpenAIProvider(client=client, model="test-model")
    request = LLMRequest(prompt="Analyze the incident", output_schema=output_schema)

    with pytest.raises(expected_error) as exc_info:
        await provider.generate(request)

    assert type(exc_info.value) is expected_error
    assert exc_info.value.__cause__ is sdk_error
    if isinstance(sdk_error, APITimeoutError):
        assert isinstance(sdk_error, APIConnectionError)
        assert not isinstance(exc_info.value, LLMConnectionError)
    client.responses.create.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "output_schema", [None, {"type": "object"}], ids=["plain-text", "structured-output"]
)
async def test_generate_propagates_unrelated_error(output_schema):
    original_error = RuntimeError("Unexpected SDK failure")
    client = MagicMock(spec=AsyncOpenAI)
    client.responses.create = AsyncMock(side_effect=original_error)
    provider = OpenAIProvider(client=client, model="test-model")
    request = LLMRequest(prompt="Analyze the incident", output_schema=output_schema)

    with pytest.raises(RuntimeError) as exc_info:
        await provider.generate(request)

    assert exc_info.value is original_error
    client.responses.create.assert_awaited_once()
