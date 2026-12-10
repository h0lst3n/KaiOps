from typing import Annotated, Any
from pydantic import BaseModel, Field

class LLMRequest(BaseModel):
    prompt: Annotated[str, Field(min_length=1)]
    system_prompt: str | None = None
    temperature: Annotated[float, Field(ge=0.0, le=1.0)] = 0.2
    max_tokens: Annotated[int, Field(gt=0)] = 1024
    output_schema: dict[str, Any] | None = None

class LLMResponse(BaseModel):
    text: Annotated[str, Field(min_length=1)]
    provider: Annotated[str, Field(min_length=1)]
    model: Annotated[str, Field(min_length=1)]
    input_tokens: Annotated[int | None, Field(ge=0)] = None
    output_tokens: Annotated[int | None, Field(ge=0)] = None