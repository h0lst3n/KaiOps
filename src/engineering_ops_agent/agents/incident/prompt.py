from pathlib import Path

from engineering_ops_agent.schemas import IncidentRequest

FILE_PATH = Path(__file__).resolve().parent / "agent.md"

def load_system_prompt() -> str:
    return FILE_PATH.read_text(encoding="utf-8")

def build_incident_prompt(incident: IncidentRequest) -> str:
    return f"""
        Analyze the following incident

        Service: {incident.service}
        Environment: {incident.environment}
        Description: {incident.description or "Not provided"}

        Logs: {"\n".join(incident.logs)}
    """