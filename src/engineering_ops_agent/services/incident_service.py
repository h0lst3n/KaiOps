import asyncio
from typing import Annotated

from fastapi import Depends
from pydantic import ValidationError

from engineering_ops_agent.agents.incident.prompt import (
    build_incident_prompt,
    load_system_prompt,
)
from engineering_ops_agent.config import Settings, get_settings
from engineering_ops_agent.exceptions import SensitiveDataDetectedError
from engineering_ops_agent.llm.dependencies import get_llm_provider
from engineering_ops_agent.llm.exceptions import (
    LLMInvalidResponseError,
    LLMTimeoutError,
)
from engineering_ops_agent.llm.protocols import LLMProvider
from engineering_ops_agent.llm.schemas import LLMRequest
from engineering_ops_agent.schemas import (
    IncidentRequest,
    IncidentResponse,
    InvestigationResult,
)
from engineering_ops_agent.services.dlp_service import (
    validate_sensitive_data,
    validate_sensitive_payload,
)
from engineering_ops_agent.services.evidence_service import build_evidence_sources
from engineering_ops_agent.services.investigation_validator import (
    validate_investigation,
)
from engineering_ops_agent.services.timeline_service import (
    build_timeline,
    sort_timeline_by_time_of_day,
)


class IncidentService:
    def __init__(
        self,
        llm_provider: Annotated[LLMProvider, Depends(get_llm_provider)],
        settings: Annotated[Settings, Depends(get_settings)],
    ) -> None:
        self._llm_provider = llm_provider
        self._settings = settings

    def _validate_incident_content(self, incident: IncidentRequest) -> None:
        for content in [incident.service, incident.description, *incident.logs]:
            if content is not None:
                validate_sensitive_data(content)

    async def analyze(self, incident: IncidentRequest) -> IncidentResponse:
        self._validate_incident_content(incident)
        evidence_sources = build_evidence_sources(logs=incident.logs)
        timeline = sort_timeline_by_time_of_day(
            entries=build_timeline(sources=evidence_sources)
        )

        llm_request = LLMRequest(
            prompt=build_incident_prompt(incident, evidence_sources, timeline),
            system_prompt=load_system_prompt(),
            max_tokens=self._settings.llm_max_output_tokens,
            output_schema=InvestigationResult.model_json_schema(),
        )

        validate_sensitive_data(llm_request.prompt)
        validate_sensitive_data(llm_request.system_prompt or "")

        try:
            async with asyncio.timeout(self._settings.llm_deadline_seconds):
                llm_response = await self._llm_provider.generate(llm_request)
        except TimeoutError as error:
            raise LLMTimeoutError("LLM execution deadline exceeded") from error

        try:
            validate_sensitive_data(llm_response.text)
            investigation = InvestigationResult.model_validate_json(llm_response.text)
            validate_investigation(
                investigation=investigation, evidence_sources=evidence_sources
            )

            incident_response = IncidentResponse(
                service=incident.service,
                environment=incident.environment,
                investigation=investigation,
                evidence_sources=evidence_sources,
            )

            validate_sensitive_payload(incident_response.model_dump(mode="json"))

        except (
            ValidationError,
            ValueError,
            SensitiveDataDetectedError,
        ) as error:
            raise LLMInvalidResponseError("Invalid LLM Response") from error

        return incident_response
