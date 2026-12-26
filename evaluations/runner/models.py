from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt

from engineering_ops_agent.constrained_types import NonBlankString, NonEmptyList
from engineering_ops_agent.schemas import IncidentRequest


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: NonBlankString
    title: NonBlankString
    evaluation_objective: NonBlankString
    request_payload: IncidentRequest
    original_request_json: NonBlankString
    expected_behavior: NonEmptyList[NonBlankString]
    critical_failure_conditions: NonEmptyList[NonBlankString]


class CaseExecutionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: NonBlankString
    started_at: datetime
    latency_ms: Annotated[float, Field(ge=0)]
    status_code: int | None
    response_body: bytes | None
    transport_error: Literal["timeout", "connection_error", "request_error"] | None


class CaseEvaluationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: NonBlankString
    http_success: bool
    schema_valid: bool | None
    request_identity_matches: bool | None
    original_sources_preserved: bool | None
    investigation_valid: bool | None


class CheckSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: NonNegativeInt
    failed: NonNegativeInt
    skipped: NonNegativeInt


class EvaluationSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_cases: NonNegativeInt
    http_success: CheckSummary
    schema_valid: CheckSummary
    request_identity_matches: CheckSummary
    original_sources_preserved: CheckSummary
    investigation_valid: CheckSummary


class RunMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: NonBlankString
    started_at: datetime
    finished_at: datetime
    target_url: NonBlankString
    git_commit: NonBlankString | None
    git_dirty: bool | None
    dataset_hash: NonBlankString
    case_ids: NonEmptyList[NonBlankString]


class CaseArtifact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: NonBlankString
    started_at: datetime
    latency_ms: Annotated[float, Field(ge=0)]
    status_code: int | None
    transport_error: Literal["timeout", "connection_error", "request_error"] | None
    response_body_file: NonBlankString | None
    evaluation: CaseEvaluationResult
