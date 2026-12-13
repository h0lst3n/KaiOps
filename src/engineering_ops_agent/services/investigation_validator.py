from collections.abc import Iterable

from engineering_ops_agent.schemas import EvidenceSource, InvestigationResult

def _collect_unique_ids(ids: Iterable[str]) -> set[str]:
    unique_ids: set[str] = set()
    for entity_id in ids:
        if entity_id in unique_ids:
            raise ValueError("Duplicate entity IDs detected")
        unique_ids.add(entity_id)
    return unique_ids


def validate_references(
    references: list[str],
    valid_ids: set[str],
) -> None:
    for reference_id in references:
        if reference_id not in valid_ids:
            raise ValueError(f"Invalid reference ID: {reference_id}")


def validate_investigation(
    investigation: InvestigationResult,
    evidence_sources: list[EvidenceSource],
) -> None:
    valid_source_ids = _collect_unique_ids(source.id for source in evidence_sources)
    valid_evidence_ids = _collect_unique_ids(item.id for item in investigation.evidence)
    valid_hypothesis_ids = _collect_unique_ids(
        hypothesis.id for hypothesis in investigation.hypotheses
    )
    _collect_unique_ids(action.id for action in investigation.proposed_actions)

    for evidence in investigation.evidence:
        validate_references(evidence.source_ids, valid_source_ids)

    for hypothesis in investigation.hypotheses:
        validate_references(hypothesis.supporting_evidence_ids, valid_evidence_ids)
        validate_references(hypothesis.contradicting_evidence_ids, valid_evidence_ids)

    for action in investigation.proposed_actions:
        validate_references(action.hypothesis_ids, valid_hypothesis_ids)
