from pathlib import Path

from engineering_ops_agent.schemas import IncidentRequest, EvidenceSource

FILE_PATH = Path(__file__).resolve().parent / "agent.md"

def load_system_prompt() -> str:
    return FILE_PATH.read_text(encoding="utf-8")

def _aggregate_logs(sources: list[EvidenceSource]) -> str:
    return "\n".join(
        f"[{source.id}] {source.content}"
        for source in sources
    )

def build_incident_prompt(
        incident: IncidentRequest,
        evidence_sources: list[EvidenceSource]) -> str:
    
    return f"""
        Analyze the following incident

        Service: {incident.service}
        Environment: {incident.environment}
        Description: {incident.description or "Not provided"}

        Logs: {_aggregate_logs(evidence_sources)}
    """