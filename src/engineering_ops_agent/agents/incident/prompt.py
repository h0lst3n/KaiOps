import json
from pathlib import Path

from engineering_ops_agent.schemas import EvidenceSource, IncidentRequest

FILE_PATH = Path(__file__).resolve().parent / "agent.md"


def load_system_prompt() -> str:
    return FILE_PATH.read_text(encoding="utf-8")


def _serialize_sources(sources: list[EvidenceSource]) -> str:
    result = [source.model_dump(mode="json") for source in sources]
    return json.dumps(result, ensure_ascii=False)


def build_incident_prompt(
    incident: IncidentRequest, evidence_sources: list[EvidenceSource]
) -> str:

    return f"""
        Analyze the following incident

        Service: {incident.service}
        Environment: {incident.environment}
        Description: {incident.description or "Not provided"}

        Evidence sources: {_serialize_sources(evidence_sources)}
    """
