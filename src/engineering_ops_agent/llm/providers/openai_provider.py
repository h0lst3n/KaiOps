from openai import (
    AsyncOpenAI,
    APIConnectionError,
    APITimeoutError,
    RateLimitError
)

from engineering_ops_agent.llm.schemas import (LLMRequest, LLMResponse)
from engineering_ops_agent.llm.exceptions import (
    LLMIncompleteResponseError,
    LLMInvalidResponseError,
    LLMEmptyResponseError,
    LLMConnectionError,
    LLMRefusalError,
    LLMRateLimitError,
    LLMTimeoutError,
)

PROVIDER_NAME = "openai"

ERROR_MAP = {
    APITimeoutError: LLMTimeoutError,
    APIConnectionError: LLMConnectionError,
    RateLimitError: LLMRateLimitError
}

RESPONSE_COMPLETION_STATUS = {
    "COMPLETED": "completed",
    "INCOMPLETE": "incomplete"
}

class OpenAIProvider:
    def __init__(
        self,
        client: AsyncOpenAI,
        model: str
    ) -> None:
        self._client = client
        self._model = model

    @staticmethod
    def check_is_request_refused(response) -> bool:
        for item in response.output:
            if item.type == "message" and any(content_item.type == "refusal" for content_item in item.content):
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
        text_config = {
            "format": {
                "type": "text"
            }
        }

        if request.output_schema is not None:
            text_config = {
                "format": {
                    "type": "json_schema",
                    "name": "structured_response",
                    "strict": True,
                    "schema": request.output_schema
                }
            }

        try:
            response = await self._client.responses.create(
                text=text_config,
                model=self._model,
                input=request.prompt,
                instructions=request.system_prompt,
                temperature=request.temperature,
                max_output_tokens=request.max_tokens,
                store=False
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
            output_tokens=usage.output_tokens if usage is not None else None
        )
