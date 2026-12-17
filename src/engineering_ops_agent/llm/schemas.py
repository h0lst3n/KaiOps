from typing import Annotated, Any

from pydantic import BaseModel, Field

from engineering_ops_agent.constrained_types import NonEmptyString, NonNegativeInt


class LLMRequest(BaseModel):
    prompt: NonEmptyString
    system_prompt: str | None = None
    temperature: Annotated[float, Field(ge=0.0, le=1.0)] = 0.2
    max_tokens: Annotated[int, Field(gt=0)] = 1024
    output_schema: dict[str, Any] | None = None


class LLMResponse(BaseModel):
    text: NonEmptyString
    provider: NonEmptyString
    model: NonEmptyString
    input_tokens: NonNegativeInt | None = None
    output_tokens: NonNegativeInt | None = None
