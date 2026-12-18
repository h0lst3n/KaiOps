import json
from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel

from engineering_ops_agent.schemas import EvidenceSource, IncidentRequest, TimelineEntry

FILE_PATH = Path(__file__).resolve().parent / "agent.md"


def load_system_prompt() -> str:
    return FILE_PATH.read_text(encoding="utf-8")


def _serialize_entries(entries: Iterable[BaseModel]) -> str:
    result = [entry.model_dump(mode="json") for entry in entries]
    return json.dumps(result, ensure_ascii=False)


def _serialize_sources(sources: list[EvidenceSource]) -> str:
    return _serialize_entries(entries=sources)


def _serialize_timeline(entries: list[TimelineEntry]) -> str:
    return _serialize_entries(entries=entries)


def build_incident_prompt(
    incident: IncidentRequest,
    evidence_sources: list[EvidenceSource],
    timeline: list[TimelineEntry],
) -> str:

    return f"""
        Analyze the following incident

        Service: {incident.service}
        Environment: {incident.environment}
        Description: {incident.description or "Not provided"}

        Evidence sources: {_serialize_sources(evidence_sources)}
        Timeline ordered by time of day: {_serialize_timeline(timeline)}
    """
