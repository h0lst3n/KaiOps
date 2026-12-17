from fastapi import Request

from engineering_ops_agent.llm.protocols import LLMProvider


def get_llm_provider(request: Request) -> LLMProvider:
    return request.app.state.llm_provider
