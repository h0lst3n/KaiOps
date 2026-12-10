from typing import Annotated
from fastapi import Depends
from pydantic import ValidationError

from engineering_ops_agent.schemas import (
    IncidentResponse,
    IncidentRequest,
    IncidentAnalysis
)
from engineering_ops_agent.llm.protocols import LLMProvider
from engineering_ops_agent.llm.dependencies import get_llm_provider
from engineering_ops_agent.llm.schemas import LLMRequest
from engineering_ops_agent.llm.exceptions import LLMInvalidResponseError
from engineering_ops_agent.agents.incident.prompt import (
    build_incident_prompt,
    load_system_prompt
)

MAX_OUTPUT_TOKENS = 1024

class IncidentService:
    def __init__(
            self,
            llm_provider: Annotated[LLMProvider, Depends(get_llm_provider)]
        ) -> None:
        self._llm_provider = llm_provider

    async def analyze(
        self,
        incident: IncidentRequest
    ) -> IncidentResponse:
        llm_request = LLMRequest(
            prompt=build_incident_prompt(incident),
            system_prompt=load_system_prompt(),
            max_tokens=MAX_OUTPUT_TOKENS,
            output_schema=IncidentAnalysis.model_json_schema()
        )
        llm_response = await self._llm_provider.generate(llm_request)

        try:
            analysis = IncidentAnalysis.model_validate_json(
                llm_response.text
            )
        except ValidationError as error:
            raise LLMInvalidResponseError(
                "Invalid LLM Response"
            ) from error

        return IncidentResponse(
            service=incident.service,
            environment=incident.environment,
            severity=analysis.severity,
            summary=analysis.summary,
            recommendations=analysis.recommendations
        )