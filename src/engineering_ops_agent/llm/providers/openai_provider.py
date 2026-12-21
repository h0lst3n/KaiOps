from openai import APIConnectionError, APITimeoutError, AsyncOpenAI, RateLimitError

from engineering_ops_agent.config import ReasoningEffort
from engineering_ops_agent.llm.exceptions import (
    LLMConnectionError,
    LLMEmptyResponseError,
    LLMIncompleteResponseError,
    LLMInvalidResponseError,
    LLMRateLimitError,
    LLMRefusalError,
    LLMTimeoutError,
)
from engineering_ops_agent.llm.schemas import LLMRequest, LLMResponse

PROVIDER_NAME = "openai"

ERROR_MAP = {
    APITimeoutError: LLMTimeoutError,
    APIConnectionError: LLMConnectionError,
    RateLimitError: LLMRateLimitError,
}

RESPONSE_COMPLETION_STATUS = {"COMPLETED": "completed", "INCOMPLETE": "incomplete"}


class OpenAIProvider:
    def __init__(
        self,
        client: AsyncOpenAI,
        model: str,
        reasoning_effort: ReasoningEffort | None = None,
    ) -> None:
        self._client = client
        self._model = model
        self._reasoning_effort = reasoning_effort

    @staticmethod
    def check_is_request_refused(response) -> bool:
        for item in response.output:
            if item.type == "message" and any(
                content_item.type == "refusal" for content_item in item.content
            ):
                return True

        return False

    @staticmethod
    def validate_response(response) -> None:
        if response.status == RESPONSE_COMPLETION_STATUS["INCOMPLETE"]:
            raise LLMIncompleteResponseError("LLM response is incomplete")

        if response.status != RESPONSE_COMPLETION_STATUS["COMPLETED"]:
            raise LLMInvalidResponseError("LLM response did not complete successfully")

        if OpenAIProvider.check_is_request_refused(response):
            raise LLMRefusalError("LLM request is refused")

        if not response.output_text.strip():
            raise LLMEmptyResponseError("Response is empty")

    async def generate(self, request: LLMRequest) -> LLMResponse:
        text_config = {"format": {"type": "text"}}
        additional_params = {}

        if self._reasoning_effort in (None, "none"):
            additional_params["temperature"] = request.temperature

        if self._reasoning_effort is not None:
            additional_params["reasoning"] = {"effort": self._reasoning_effort}

        if request.output_schema is not None:
            text_config = {
                "format": {
                    "type": "json_schema",
                    "name": "structured_response",
                    "strict": True,
                    "schema": request.output_schema,
                }
            }

        try:
            response = await self._client.responses.create(
                text=text_config,
                model=self._model,
                input=request.prompt,
                instructions=request.system_prompt,
                max_output_tokens=request.max_tokens,
                store=False,
                **additional_params,
            )
        except tuple(ERROR_MAP) as error:
            for source, target in ERROR_MAP.items():
                if isinstance(error, source):
                    raise target("LLM provider request failed") from error

            raise

        self.validate_response(response)

        usage = response.usage

        return LLMResponse(
            text=response.output_text,
            provider=PROVIDER_NAME,
            model=response.model,
            input_tokens=usage.input_tokens if usage is not None else None,
            output_tokens=usage.output_tokens if usage is not None else None,
        )
