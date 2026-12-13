import pytest

from engineering_ops_agent.agents.incident.prompt import build_incident_prompt
from engineering_ops_agent.schemas import Environment, EvidenceSource, IncidentRequest


def test_build_incident_prompt_preserves_metadata_and_ordered_sources():
    logs = ["  Connection timed out  ", "Retry scheduled\nBackoff: 250 ms"]
    incident = IncidentRequest(
        service="checkout",
        environment=Environment.STAGING,
        description="Checkout failed after deployment.",
        logs=logs,
    )
    sources = [
        EvidenceSource(id="LOG-003", source_type="log", content=logs[0]),
        EvidenceSource(id="LOG-001", source_type="log", content=logs[1]),
    ]

    prompt = build_incident_prompt(incident, sources)

    assert "Service: checkout\n" in prompt
    assert "Environment: staging\n" in prompt
    assert "Description: Checkout failed after deployment.\n" in prompt
    assert f"Logs: [LOG-003] {logs[0]}\n[LOG-001] {logs[1]}\n" in prompt


@pytest.mark.parametrize(
    "description_fields",
    [{}, {"description": None}, {"description": ""}],
    ids=["omitted", "null", "empty"],
)
def test_build_incident_prompt_defaults_missing_description(description_fields):
    incident = IncidentRequest.model_validate(
        {
            "service": "checkout",
            "environment": "staging",
            "logs": ["Connection timed out"],
            **description_fields,
        }
    )
    sources = [
        EvidenceSource(id="LOG-001", source_type="log", content=incident.logs[0])
    ]

    assert "Description: Not provided\n" in build_incident_prompt(incident, sources)
