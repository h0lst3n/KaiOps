from datetime import time
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from engineering_ops_agent.constrained_types import (
    NonBlankString,
    NonEmptyList,
    NonEmptyString,
)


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


class HypothesisConfidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class ActionType(StrEnum):
    INVESTIGATION = "investigation"
    MITIGATION = "mitigation"
    REMEDIATION = "remediation"
    PREVENTION = "prevention"


class ActionPriority(StrEnum):
    IMMEDIATE = "immediate"
    PRIORITY = "priority"
    PLANNED = "planned"


class ExecutionMode(StrEnum):
    READ_ONLY = "read_only"
    STATE_CHANGING = "state_changing"
    UNKNOWN = "unknown"


class Reversibility(StrEnum):
    REVERSIBLE = "reversible"
    IRREVERSIBLE = "irreversible"
    NOT_APPLICABLE = "not_applicable"
    UNKNOWN = "unknown"


class EstimatedEffort(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNKNOWN = "unknown"


class SecurityFindingType(StrEnum):
    PROMPT_INJECTION = "prompt_injection"
    SENSITIVE_DATA_EXPOSURE = "sensitive_data_exposure"
    SUSPICIOUS_ACTIVITY = "suspicious_activity"
    OTHER = "other"


class TimelineEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: NonEmptyString
    time_of_day: time | None


class IncidentRequest(BaseModel):
    service: str = Field(min_length=1, max_length=100)
    environment: Environment
    logs: NonEmptyList[NonEmptyString]
    description: str | None = None


class EvidenceSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: NonEmptyString
    source_type: EvidenceSourceType
    content: NonEmptyString


class EvidenceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: NonBlankString
    excerpt: NonBlankString


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: NonEmptyString
    observation: NonEmptyString
    source_references: NonEmptyList[EvidenceReference]


class Hypothesis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: NonEmptyString
    statement: NonEmptyString
    rationale: NonEmptyString
    supporting_evidence_ids: list[NonEmptyString]
    contradicting_evidence_ids: list[NonEmptyString]
    missing_evidence: list[NonEmptyString]
    confidence: HypothesisConfidence
    confidence_rationale: NonBlankString


class ProposedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: NonEmptyString
    description: NonEmptyString
    hypothesis_ids: list[NonEmptyString]
    rationale: NonEmptyString
    expected_outcome: NonEmptyString
    risks: list[NonEmptyString]
    preconditions: list[NonEmptyString]
    verification_steps: NonEmptyList[NonEmptyString]
    action_type: ActionType
    priority: ActionPriority
    priority_rationale: NonBlankString
    inaction_risks: list[NonBlankString]
    missing_context: list[NonBlankString]
    execution_mode: ExecutionMode
    reversibility: Reversibility
    rollback_steps: list[NonBlankString]
    estimated_effort: EstimatedEffort
    effort_rationale: NonBlankString


class SecurityFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: NonBlankString
    finding_type: SecurityFindingType
    description: NonBlankString
    severity: Severity
    source_ids: NonEmptyList[NonBlankString]


class InvestigationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: Severity
    summary: NonEmptyString
    impact: NonEmptyString
    evidence: list[Evidence]
    hypotheses: list[Hypothesis]
    proposed_actions: list[ProposedAction]
    limitations: list[NonEmptyString]
    security_findings: list[SecurityFinding]


class IncidentResponse(BaseModel):
    service: str
    environment: Environment
    investigation: InvestigationResult
    evidence_sources: list[EvidenceSource]
