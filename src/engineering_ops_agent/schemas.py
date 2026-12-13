from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

class Environment(StrEnum):
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class EvidenceSourceType(StrEnum):
    LOG = "log"


class ActionType(StrEnum):
    INVESTIGATION = "investigation"
    MITIGATION = "mitigation"
    REMEDIATION = "remediation"
    PREVENTION = "prevention"


class ActionPriority(StrEnum):
    IMMEDIATE = "immediate"
    PRIORITY = "priority"
    PLANNED = "planned"


class IncidentRequest(BaseModel):
    service: str = Field(min_length=1, max_length=100)
    environment: Environment
    logs: list[Annotated[str, Field(min_length=1)]] = Field(min_length=1)
    description: str | None = None


class EvidenceSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    source_type: EvidenceSourceType
    content: str = Field(min_length=1)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    observation: str = Field(min_length=1)
    source_ids: list[Annotated[str, Field(min_length=1)]] = Field(min_length=1)


class Hypothesis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    statement: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    supporting_evidence_ids: list[Annotated[str, Field(min_length=1)]] = Field(
        min_length=1
    )
    contradicting_evidence_ids: list[Annotated[str, Field(min_length=1)]]
    missing_evidence: list[Annotated[str, Field(min_length=1)]]


class ProposedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    hypothesis_ids: list[Annotated[str, Field(min_length=1)]]
    rationale: str = Field(min_length=1)
    expected_outcome: str = Field(min_length=1)
    risks: list[Annotated[str, Field(min_length=1)]]
    preconditions: list[Annotated[str, Field(min_length=1)]]
    verification_steps: list[Annotated[str, Field(min_length=1)]] = Field(min_length=1)
    action_type: ActionType
    priority: ActionPriority


class InvestigationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: Severity
    summary: str = Field(min_length=1)
    impact: str = Field(min_length=1)
    evidence: list[Evidence]
    hypotheses: list[Hypothesis]
    proposed_actions: list[ProposedAction]
    limitations: list[Annotated[str, Field(min_length=1)]]


class IncidentResponse(BaseModel):
    service: str
    environment: Environment
    investigation: InvestigationResult
    evidence_sources: list[EvidenceSource]
