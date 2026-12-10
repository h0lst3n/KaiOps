from enum import StrEnum
from pydantic import BaseModel, Field, ConfigDict

class Environment(StrEnum):
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"

class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

class IncidentResponse(BaseModel):
    service: str
    environment: Environment
    severity: Severity
    summary: str
    recommendations: list[str]

class IncidentRequest(BaseModel):
    service: str = Field(min_length=1, max_length=100)
    environment: Environment
    logs: list[str] = Field(min_length=1)
    description: str | None = None

class IncidentAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: Severity
    summary: str
    recommendations: list[str]