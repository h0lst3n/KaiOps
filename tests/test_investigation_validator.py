import pytest

from engineering_ops_agent.schemas import (
    EvidenceSource,
    EvidenceSourceType,
    InvestigationResult,
)
from engineering_ops_agent.services.investigation_validator import (
    validate_investigation,
    validate_references,
)


@pytest.fixture
def evidence_sources():
    return [
        EvidenceSource(
            id="LOG-001",
            source_type=EvidenceSourceType.LOG,
            content="The connection pool reached capacity.",
        ),
        EvidenceSource(
            id="LOG-002",
            source_type=EvidenceSourceType.LOG,
            content="Some requests succeeded during the incident.",
        ),
    ]


@pytest.fixture
def investigation():
    return InvestigationResult.model_validate(
        {
            "severity": "high",
            "summary": "Checkout requests timed out.",
            "impact": "Some customers could not complete checkout.",
            "evidence": [
                {
                    "id": "EVID-001",
                    "observation": "The connection pool reached capacity.",
                    "source_ids": ["LOG-001"],
                },
                {
                    "id": "EVID-002",
                    "observation": "Some requests succeeded.",
                    "source_ids": ["LOG-002"],
                },
            ],
            "hypotheses": [
                {
                    "id": "HYP-001",
                    "statement": "Pool saturation contributed to checkout timeouts.",
                    "rationale": "Pool saturation coincided with timeouts.",
                    "supporting_evidence_ids": ["EVID-001"],
                    "contradicting_evidence_ids": ["EVID-002"],
                    "missing_evidence": [
                        "Database connection count before the incident"
                    ],
                },
            ],
            "proposed_actions": [
                {
                    "id": "ACT-001",
                    "description": "Review connection pool metrics.",
                    "hypothesis_ids": ["HYP-001"],
                    "rationale": "Metrics can clarify the timing of saturation.",
                    "expected_outcome": "Determine whether saturation preceded timeouts.",
                    "risks": [],
                    "preconditions": [],
                    "verification_steps": ["Compare utilization and checkout latency."],
                    "action_type": "investigation",
                    "priority": "immediate",
                },
            ],
            "limitations": ["Only a short window of incident logs was provided."],
        }
    )


@pytest.mark.parametrize(
    ("references", "valid_ids"),
    [
        (["LOG-002", "LOG-001"], {"LOG-001", "LOG-002"}),
        ([], {"LOG-001"}),
        ([], set()),
    ],
    ids=["known-references", "empty-references", "empty-references-and-targets"],
)
def test_validate_references_accepts_valid_references(references, valid_ids):
    validate_references(references, valid_ids)


@pytest.mark.parametrize(
    ("references", "valid_ids"),
    [(["LOG-001", "LOG-999"], {"LOG-001"}), (["LOG-999"], set())],
    ids=["unknown-reference", "no-valid-targets"],
)
def test_validate_references_reports_invalid_id(references, valid_ids):
    with pytest.raises(ValueError, match="LOG-999"):
        validate_references(references, valid_ids)


def test_validate_investigation_accepts_valid_relationships_without_mutation(
    investigation, evidence_sources
):
    original_investigation = investigation.model_dump()
    original_sources = [source.model_dump() for source in evidence_sources]

    validate_investigation(investigation, evidence_sources)

    assert investigation.model_dump() == original_investigation
    assert [source.model_dump() for source in evidence_sources] == original_sources


def test_validate_investigation_accepts_empty_collections(investigation):
    investigation.evidence.clear()
    investigation.hypotheses.clear()
    investigation.proposed_actions.clear()
    investigation.limitations.clear()

    validate_investigation(investigation, [])


@pytest.mark.parametrize(
    "collection", ["sources", "evidence", "hypotheses", "proposed_actions"]
)
def test_validate_investigation_rejects_duplicate_entity_ids(
    investigation, evidence_sources, collection
):
    entities = (
        evidence_sources
        if collection == "sources"
        else getattr(investigation, collection)
    )
    entities.append(entities[0].model_copy())

    with pytest.raises(ValueError, match="Duplicate entity IDs"):
        validate_investigation(investigation, evidence_sources)


@pytest.mark.parametrize(
    ("collection", "field", "unknown_id"),
    [
        ("evidence", "source_ids", "LOG-999"),
        ("hypotheses", "supporting_evidence_ids", "EVID-999"),
        ("hypotheses", "contradicting_evidence_ids", "EVID-999"),
        ("proposed_actions", "hypothesis_ids", "HYP-999"),
    ],
)
def test_validate_investigation_rejects_unknown_references(
    investigation, evidence_sources, collection, field, unknown_id
):
    getattr(getattr(investigation, collection)[0], field).append(unknown_id)

    with pytest.raises(ValueError, match=unknown_id):
        validate_investigation(investigation, evidence_sources)


def test_validate_investigation_accepts_action_without_hypothesis_references(
    investigation, evidence_sources
):
    investigation.proposed_actions[0].hypothesis_ids.clear()

    validate_investigation(investigation, evidence_sources)
