from typing import Annotated
from fastapi import APIRouter, Depends

from engineering_ops_agent.schemas import (
    IncidentRequest,
    IncidentResponse
)

from engineering_ops_agent.services.incident_service import (
    IncidentService
)

router = APIRouter(
    prefix="/incidents",
    tags=["Incidents"],
)

@router.post("/analyze")
async def analyze_incident(
    incident: IncidentRequest,
    service: Annotated[IncidentService, Depends(IncidentService)]
) -> IncidentResponse:
    return await service.analyze(incident)