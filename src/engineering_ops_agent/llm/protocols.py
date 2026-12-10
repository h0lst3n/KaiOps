from typing import Protocol
from engineering_ops_agent.llm.schemas import (LLMRequest, LLMResponse)

class LLMProvider(Protocol):
    async def generate(self, request: LLMRequest) -> LLMResponse:
        ...