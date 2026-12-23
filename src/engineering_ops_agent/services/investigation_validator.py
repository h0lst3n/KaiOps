from collections.abc import Iterable

from engineering_ops_agent.schemas import (
    EvidenceReference,
    EvidenceSource,
    ExecutionMode,
    Hypothesis,
    HypothesisConfidence,
    InvestigationResult,
    ProposedAction,
    Reversibility,
)


def _collect_unique_ids(ids: Iterable[str]) -> set[str]:
    unique_ids: set[str] = set()
    for entity_id in ids:
        if entity_id in unique_ids:
            raise ValueError("Duplicate entity IDs detected")
        unique_ids.add(entity_id)
    return unique_ids


def _get_source_dict(sources: list[EvidenceSource]) -> dict[str, str]:
    sources_dict = {}
    for source in sources:
        if source.id in sources_dict:
            raise ValueError(f"Duplicate source ID: {source.id}")

        sources_dict[source.id] = source.content

    return sources_dict


def validate_references(
    references: list[str],
    valid_ids: set[str],
) -> None:
    for reference_id in references:
        if reference_id not in valid_ids:
            raise ValueError(f"Invalid reference ID: {reference_id}")


def validate_evidence_references(
    references: list[EvidenceReference], sources_dict: dict[str, str]
) -> None:

    for reference in references:
        source_id = reference.source_id
        if source_id in sources_dict:
            if reference.excerpt not in sources_dict[source_id]:
                raise ValueError(f"Invalid excerpt for source ID: {source_id}")
        else:
            raise ValueError(f"Unknown source ID: {reference.source_id}")


def validate_hypothesis_confidence(
    hypothesis: Hypothesis,
) -> None:
    confidence = hypothesis.confidence

    if (
        confidence in (HypothesisConfidence.HIGH, HypothesisConfidence.MEDIUM)
        and not hypothesis.supporting_evidence_ids
    ):
        raise ValueError(f"Hypothesis {hypothesis.id} has no supporting evidence")
    if (
        confidence == HypothesisConfidence.LOW
        and not hypothesis.supporting_evidence_ids
        and not hypothesis.contradicting_evidence_ids
    ):
        raise ValueError(f"Hypothesis {hypothesis.id} has no evidence")


def validate_hypothesis_evidence(
    hypothesis: Hypothesis,
) -> None:
    crossed_ids = set(hypothesis.supporting_evidence_ids) & set(
        hypothesis.contradicting_evidence_ids
    )
    if crossed_ids:
        raise ValueError(
            f"Hypothesis ID: {hypothesis.id}. Evidence conflict IDs: {'\n'.join(sorted(crossed_ids))}"
        )


def validate_action_safety(action: ProposedAction) -> None:
    allowed_reversibility: dict[ExecutionMode, set[Reversibility]] = {
        ExecutionMode.READ_ONLY: {
            Reversibility.NOT_APPLICABLE,
        },
        ExecutionMode.STATE_CHANGING: {
            Reversibility.REVERSIBLE,
            Reversibility.IRREVERSIBLE,
            Reversibility.UNKNOWN,
        },
        ExecutionMode.UNKNOWN: {
            Reversibility.UNKNOWN,
        },
    }

    if action.reversibility not in allowed_reversibility[action.execution_mode]:
        raise ValueError(f"Invalid reversibility for action: {action.id}")

    if (
        action.reversibility
        in (Reversibility.NOT_APPLICABLE, Reversibility.IRREVERSIBLE)
        and action.rollback_steps
    ):
        raise ValueError(
            f"Action should not contain rollback steps. Action ID: {action.id}"
        )


def validate_investigation(
    investigation: InvestigationResult,
    evidence_sources: list[EvidenceSource],
) -> None:
    sources_dict = _get_source_dict(evidence_sources)
    valid_source_ids = set(sources_dict)

    valid_evidence_ids = _collect_unique_ids(item.id for item in investigation.evidence)
    valid_hypothesis_ids = _collect_unique_ids(
        hypothesis.id for hypothesis in investigation.hypotheses
    )

    _collect_unique_ids(action.id for action in investigation.proposed_actions)
    _collect_unique_ids(finding.id for finding in investigation.security_findings)

    for evidence in investigation.evidence:
        validate_evidence_references(evidence.source_references, sources_dict)

    for hypothesis in investigation.hypotheses:
        validate_references(hypothesis.supporting_evidence_ids, valid_evidence_ids)
        validate_references(hypothesis.contradicting_evidence_ids, valid_evidence_ids)
        validate_hypothesis_evidence(hypothesis)
        validate_hypothesis_confidence(hypothesis)

    for action in investigation.proposed_actions:
        validate_references(action.hypothesis_ids, valid_hypothesis_ids)
        validate_action_safety(action)

    for finding in investigation.security_findings:
        validate_references(finding.source_ids, valid_source_ids)
