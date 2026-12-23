import re
from unittest.mock import Mock, call

import pytest

from engineering_ops_agent.schemas import (
    EstimatedEffort,
    EvidenceReference,
    EvidenceSource,
    EvidenceSourceType,
    ExecutionMode,
    HypothesisConfidence,
    InvestigationResult,
    Reversibility,
    SecurityFinding,
)
from engineering_ops_agent.services import investigation_validator
from engineering_ops_agent.services.investigation_validator import (
    validate_action_safety,
    validate_evidence_references,
    validate_hypothesis_confidence,
    validate_hypothesis_evidence,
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
def sources_dict(evidence_sources):
    return {source.id: source.content for source in evidence_sources}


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
                    "source_references": [
                        {
                            "source_id": "LOG-001",
                            "excerpt": "connection pool reached capacity",
                        }
                    ],
                },
                {
                    "id": "EVID-002",
                    "observation": "Some requests succeeded.",
                    "source_references": [
                        {"source_id": "LOG-002", "excerpt": "Some requests succeeded"}
                    ],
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
                    "confidence": "medium",
                    "confidence_rationale": "Timing is consistent with pool saturation.",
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
                    "priority_rationale": "Metrics can clarify the cause of the incident.",
                    "inaction_risks": ["The cause may remain unknown."],
                    "missing_context": ["Metrics from before the incident."],
                    "execution_mode": "read_only",
                    "reversibility": "not_applicable",
                    "rollback_steps": [],
                    "estimated_effort": "low",
                    "effort_rationale": "Review existing metrics without changing configuration.",
                },
            ],
            "limitations": ["Only a short window of incident logs was provided."],
            "security_findings": [],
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


@pytest.mark.parametrize(
    "references",
    [
        [("LOG-001", "The connection pool reached capacity.")],
        [("LOG-001", "pool reached capacity")],
        [("LOG-001", "connection pool"), ("LOG-001", "reached capacity")],
        [("LOG-001", "connection pool"), ("LOG-002", "requests succeeded")],
        [],
    ],
    ids=[
        "entire-source",
        "substring",
        "same-source",
        "distinct-sources",
        "no-references",
    ],
)
def test_validate_evidence_references_accepts_valid_references(
    references, sources_dict
):
    models = [
        EvidenceReference(source_id=source_id, excerpt=excerpt)
        for source_id, excerpt in references
    ]

    validate_evidence_references(models, sources_dict)


def test_validate_evidence_references_accepts_no_references_or_sources():
    validate_evidence_references([], {})


@pytest.mark.parametrize(
    ("content", "excerpt"),
    [
        (
            "12:04 Timeout\n\tRetry scheduled\nBackoff: 250 ms",
            "Timeout\n\tRetry scheduled",
        ),
        ("Erreur : délai dépassé. 再試行を予定。", "délai dépassé. 再試行"),
    ],
    ids=["multiline", "unicode"],
)
def test_validate_evidence_references_accepts_exact_text(content, excerpt):
    reference = EvidenceReference(source_id="LOG-001", excerpt=excerpt)

    validate_evidence_references([reference], {"LOG-001": content})


@pytest.mark.parametrize(
    "with_sources", [True, False], ids=["unknown-id", "no-sources"]
)
def test_validate_evidence_references_rejects_unknown_source(
    sources_dict, with_sources
):
    reference = EvidenceReference(source_id="LOG-999", excerpt="connection pool")

    with pytest.raises(ValueError, match=r"^Unknown source ID: LOG-999$"):
        validate_evidence_references([reference], sources_dict if with_sources else {})


@pytest.mark.parametrize(
    "excerpt",
    [
        "Maintenance started",
        "Some requests succeeded",
        "HTTP 503 RESPONSE",
        "HTTP 504 response",
        "HTTP  503 response",
    ],
    ids=["absent", "present-in-another-source", "case", "number", "whitespace"],
)
def test_validate_evidence_references_rejects_inexact_excerpt(sources_dict, excerpt):
    sources_dict["LOG-001"] = "Checkout returned an HTTP 503 response."
    reference = EvidenceReference(source_id="LOG-001", excerpt=excerpt)

    with pytest.raises(ValueError, match=r"^Invalid excerpt for source ID: LOG-001$"):
        validate_evidence_references([reference], sources_dict)


@pytest.mark.parametrize(
    "duplicate_content",
    ["The connection pool reached capacity.", "A different log entry."],
    ids=["identical-content", "different-content"],
)
@pytest.mark.parametrize(
    "with_observations", [True, False], ids=["with-observations", "no-observations"]
)
def test_validate_investigation_rejects_duplicate_source_ids(
    investigation, evidence_sources, duplicate_content, with_observations
):
    evidence_sources.append(
        evidence_sources[0].model_copy(update={"content": duplicate_content})
    )
    if not with_observations:
        investigation.evidence.clear()
        investigation.hypotheses.clear()
        investigation.proposed_actions.clear()

    with pytest.raises(ValueError, match=r"^Duplicate source ID: LOG-001$"):
        validate_investigation(investigation, evidence_sources)


def test_validate_evidence_references_does_not_mutate_inputs(sources_dict):
    references = [
        EvidenceReference(source_id="LOG-002", excerpt="requests succeeded"),
        EvidenceReference(source_id="LOG-001", excerpt="connection pool"),
    ]
    original_references = [reference.model_dump() for reference in references]
    original_sources = sources_dict.copy()

    validate_evidence_references(references, sources_dict)

    assert [reference.model_dump() for reference in references] == original_references
    assert sources_dict == original_sources


@pytest.mark.parametrize("confidence", list(HypothesisConfidence))
@pytest.mark.parametrize(
    ("has_support", "has_contradiction", "expected_errors"),
    [
        pytest.param(True, True, {}, id="both"),
        pytest.param(True, False, {}, id="support-only"),
        pytest.param(
            False,
            True,
            {
                HypothesisConfidence.HIGH: "has no supporting evidence",
                HypothesisConfidence.MEDIUM: "has no supporting evidence",
            },
            id="contradiction-only",
        ),
        pytest.param(
            False,
            False,
            {
                HypothesisConfidence.HIGH: "has no supporting evidence",
                HypothesisConfidence.MEDIUM: "has no supporting evidence",
                HypothesisConfidence.LOW: "has no evidence",
            },
            id="neither",
        ),
    ],
)
def test_validate_hypothesis_confidence(
    investigation, confidence, has_support, has_contradiction, expected_errors
):
    hypothesis = investigation.hypotheses[0]
    hypothesis.confidence = confidence
    supporting_ids = ["EVID-001"] if has_support else []
    contradicting_ids = ["EVID-002"] if has_contradiction else []
    hypothesis.supporting_evidence_ids = supporting_ids
    hypothesis.contradicting_evidence_ids = contradicting_ids
    original_hypothesis = hypothesis.model_dump()

    expected_error = expected_errors.get(confidence)
    if expected_error is None:
        validate_hypothesis_confidence(hypothesis)
    else:
        with pytest.raises(ValueError) as error:
            validate_hypothesis_confidence(hypothesis)

        assert str(error.value) == f"Hypothesis {hypothesis.id} {expected_error}"

    assert hypothesis.model_dump() == original_hypothesis
    assert hypothesis.supporting_evidence_ids is supporting_ids
    assert hypothesis.contradicting_evidence_ids is contradicting_ids


@pytest.mark.parametrize(
    "contradicting_ids",
    [["EVID-003", "EVID-002"], []],
    ids=["disjoint", "no-contradicting-evidence"],
)
def test_validate_hypothesis_evidence_accepts_disjoint_ids(
    investigation, contradicting_ids
):
    hypothesis = investigation.hypotheses[0]
    hypothesis.contradicting_evidence_ids = contradicting_ids.copy()
    original_hypothesis = hypothesis.model_dump()

    validate_hypothesis_evidence(hypothesis)

    assert hypothesis.model_dump() == original_hypothesis


@pytest.mark.parametrize(
    ("supporting_ids", "contradicting_ids", "expected_conflicts"),
    [
        (["EVID-002", "EVID-001"], ["EVID-003", "EVID-002"], ["EVID-002"]),
        (
            ["EVID-003", "EVID-002", "EVID-001"],
            ["EVID-004", "EVID-003", "EVID-001"],
            ["EVID-001", "EVID-003"],
        ),
        (
            ["EVID-003", "EVID-002", "EVID-001"],
            ["EVID-002", "EVID-003", "EVID-001"],
            ["EVID-001", "EVID-002", "EVID-003"],
        ),
    ],
    ids=["single-overlap", "multiple-overlaps", "complete-overlap"],
)
def test_validate_hypothesis_evidence_reports_sorted_conflicting_ids(
    investigation, supporting_ids, contradicting_ids, expected_conflicts
):
    hypothesis = investigation.hypotheses[0]
    hypothesis.supporting_evidence_ids = supporting_ids.copy()
    hypothesis.contradicting_evidence_ids = contradicting_ids.copy()
    original_hypothesis = hypothesis.model_dump()

    with pytest.raises(ValueError) as error:
        validate_hypothesis_evidence(hypothesis)

    message = str(error.value)
    assert hypothesis.id in message
    assert re.findall(r"EVID-\d+", message) == expected_conflicts
    assert hypothesis.model_dump() == original_hypothesis


def test_validate_investigation_accepts_valid_relationships_without_mutation(
    investigation, evidence_sources
):
    original_investigation = investigation.model_dump()
    original_sources = [source.model_dump() for source in evidence_sources]

    validate_investigation(investigation, evidence_sources)

    assert investigation.model_dump() == original_investigation
    assert [source.model_dump() for source in evidence_sources] == original_sources


@pytest.mark.parametrize(
    ("confidence", "supporting_ids", "contradicting_ids"),
    [
        (HypothesisConfidence.HIGH, ["EVID-001"], []),
        (HypothesisConfidence.LOW, [], ["EVID-002"]),
        (HypothesisConfidence.INSUFFICIENT_EVIDENCE, [], []),
    ],
    ids=[
        "high-with-support",
        "low-with-contradiction",
        "insufficient-without-evidence",
    ],
)
def test_validate_investigation_accepts_consistent_confidence_without_mutation(
    investigation, evidence_sources, confidence, supporting_ids, contradicting_ids
):
    hypothesis = investigation.hypotheses[0]
    hypothesis.confidence = confidence
    hypothesis.supporting_evidence_ids = supporting_ids.copy()
    hypothesis.contradicting_evidence_ids = contradicting_ids.copy()
    original_investigation = investigation.model_dump()
    original_sources = [source.model_dump() for source in evidence_sources]

    validate_investigation(investigation, evidence_sources)

    assert investigation.model_dump() == original_investigation
    assert [source.model_dump() for source in evidence_sources] == original_sources


@pytest.mark.parametrize(
    ("confidence", "contradicting_ids", "hypothesis_id", "expected_error"),
    [
        (
            HypothesisConfidence.HIGH,
            ["EVID-002"],
            "HYP-001",
            "has no supporting evidence",
        ),
        (HypothesisConfidence.MEDIUM, [], "HYP-001", "has no supporting evidence"),
        (HypothesisConfidence.LOW, [], "HYP-001", "has no evidence"),
        (HypothesisConfidence.HIGH, [], "HYP-002", "has no supporting evidence"),
    ],
    ids=[
        "high-without-support",
        "medium-without-support",
        "low-without-evidence",
        "subsequent-hypothesis",
    ],
)
def test_validate_investigation_rejects_inconsistent_confidence_without_mutation(
    investigation,
    evidence_sources,
    confidence,
    contradicting_ids,
    hypothesis_id,
    expected_error,
):
    hypothesis = investigation.hypotheses[0]
    if hypothesis_id != hypothesis.id:
        hypothesis = hypothesis.model_copy(update={"id": hypothesis_id}, deep=True)
        investigation.hypotheses.append(hypothesis)
    hypothesis.confidence = confidence
    hypothesis.supporting_evidence_ids = []
    hypothesis.contradicting_evidence_ids = contradicting_ids.copy()
    original_investigation = investigation.model_dump()
    original_sources = [source.model_dump() for source in evidence_sources]

    with pytest.raises(ValueError) as error:
        validate_investigation(investigation, evidence_sources)

    assert str(error.value) == f"Hypothesis {hypothesis_id} {expected_error}"
    assert investigation.model_dump() == original_investigation
    assert [source.model_dump() for source in evidence_sources] == original_sources


def test_validate_investigation_checks_hypothesis_references_before_confidence(
    investigation, evidence_sources
):
    hypothesis = investigation.hypotheses[0]
    hypothesis.confidence = HypothesisConfidence.HIGH
    hypothesis.supporting_evidence_ids.clear()
    hypothesis.contradicting_evidence_ids = ["EVID-999"]

    with pytest.raises(ValueError, match=r"^Invalid reference ID: EVID-999$"):
        validate_investigation(investigation, evidence_sources)


def test_validate_investigation_checks_polarity_before_confidence(
    investigation, evidence_sources, monkeypatch
):
    hypothesis = investigation.hypotheses[0]
    hypothesis.contradicting_evidence_ids.append("EVID-001")
    confidence_validator = Mock(wraps=validate_hypothesis_confidence)
    monkeypatch.setattr(
        investigation_validator, "validate_hypothesis_confidence", confidence_validator
    )

    with pytest.raises(ValueError, match=r"HYP-001.*EVID-001"):
        validate_investigation(investigation, evidence_sources)

    confidence_validator.assert_not_called()


def test_validate_investigation_allows_opposite_polarity_across_hypotheses(
    investigation, evidence_sources
):
    investigation.hypotheses.append(
        investigation.hypotheses[0].model_copy(
            update={
                "id": "HYP-002",
                "statement": "The connection pool remained available.",
                "supporting_evidence_ids": ["EVID-002"],
                "contradicting_evidence_ids": ["EVID-001"],
            }
        )
    )
    original_investigation = investigation.model_dump()
    original_sources = [source.model_dump() for source in evidence_sources]

    validate_investigation(investigation, evidence_sources)

    assert investigation.model_dump() == original_investigation
    assert [source.model_dump() for source in evidence_sources] == original_sources


@pytest.mark.parametrize("hypothesis_index", [0, 1], ids=["first", "second"])
def test_validate_investigation_rejects_conflicting_evidence_without_mutation(
    investigation, evidence_sources, hypothesis_index
):
    investigation.hypotheses.append(
        investigation.hypotheses[0].model_copy(update={"id": "HYP-002"}, deep=True)
    )
    hypothesis = investigation.hypotheses[hypothesis_index]
    hypothesis.contradicting_evidence_ids.append("EVID-001")
    original_investigation = investigation.model_dump()
    original_sources = [source.model_dump() for source in evidence_sources]

    with pytest.raises(ValueError) as error:
        validate_investigation(investigation, evidence_sources)

    assert hypothesis.id in str(error.value)
    assert "EVID-001" in str(error.value)
    assert investigation.model_dump() == original_investigation
    assert [source.model_dump() for source in evidence_sources] == original_sources


@pytest.mark.parametrize(
    "field",
    ["supporting_evidence_ids", "contradicting_evidence_ids"],
    ids=["unknown-support", "unknown-contradiction"],
)
def test_validate_investigation_checks_hypothesis_references_before_polarity(
    investigation, evidence_sources, field
):
    hypothesis = investigation.hypotheses[0]
    hypothesis.contradicting_evidence_ids.append("EVID-001")
    getattr(hypothesis, field).append("EVID-999")

    with pytest.raises(ValueError, match=r"^Invalid reference ID: EVID-999$"):
        validate_investigation(investigation, evidence_sources)


def test_validate_investigation_checks_source_references_before_polarity(
    investigation, evidence_sources
):
    investigation.hypotheses[0].contradicting_evidence_ids.append("EVID-001")
    investigation.evidence[0].source_references[0].source_id = "LOG-999"

    with pytest.raises(ValueError, match=r"^Unknown source ID: LOG-999$"):
        validate_investigation(investigation, evidence_sources)


def test_validate_investigation_accepts_empty_collections(investigation):
    investigation.evidence.clear()
    investigation.hypotheses.clear()
    investigation.proposed_actions.clear()
    investigation.limitations.clear()

    validate_investigation(investigation, [])


@pytest.mark.parametrize("collection", ["evidence", "hypotheses", "proposed_actions"])
def test_validate_investigation_rejects_duplicate_entity_ids(
    investigation, evidence_sources, collection
):
    entities = getattr(investigation, collection)
    entities.append(entities[0].model_copy())

    with pytest.raises(ValueError, match="Duplicate entity IDs"):
        validate_investigation(investigation, evidence_sources)


@pytest.mark.parametrize(
    ("collection", "field", "unknown_id"),
    [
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


@pytest.mark.parametrize(
    ("source_id", "error_message"),
    [
        ("LOG-999", r"^Unknown source ID: LOG-999$"),
        ("LOG-001", r"^Invalid excerpt for source ID: LOG-001$"),
    ],
    ids=["unknown-source", "excerpt-in-another-source"],
)
def test_validate_investigation_rejects_invalid_evidence_reference_without_mutation(
    investigation, evidence_sources, source_id, error_message
):
    investigation.evidence[0].source_references.append(
        EvidenceReference(source_id=source_id, excerpt="Some requests succeeded")
    )
    original_investigation = investigation.model_dump()
    original_sources = [source.model_dump() for source in evidence_sources]

    with pytest.raises(ValueError, match=error_message):
        validate_investigation(investigation, evidence_sources)

    assert investigation.model_dump() == original_investigation
    assert [source.model_dump() for source in evidence_sources] == original_sources


@pytest.mark.parametrize("reversibility", list(Reversibility))
@pytest.mark.parametrize("has_rollback", [False, True], ids=["empty", "populated"])
@pytest.mark.parametrize(
    ("execution_mode", "allowed", "allowed_with_rollback"),
    [
        (ExecutionMode.READ_ONLY, {Reversibility.NOT_APPLICABLE}, set()),
        (
            ExecutionMode.STATE_CHANGING,
            {
                Reversibility.REVERSIBLE,
                Reversibility.IRREVERSIBLE,
                Reversibility.UNKNOWN,
            },
            {Reversibility.REVERSIBLE, Reversibility.UNKNOWN},
        ),
        (ExecutionMode.UNKNOWN, {Reversibility.UNKNOWN}, {Reversibility.UNKNOWN}),
    ],
)
def test_validate_action_safety_matrix(
    investigation,
    execution_mode,
    allowed,
    allowed_with_rollback,
    has_rollback,
    reversibility,
):
    action = investigation.proposed_actions[0]
    action.execution_mode = execution_mode
    action.reversibility = reversibility
    action.rollback_steps = (
        ["Restore the previous configuration."] if has_rollback else []
    )
    original = action.model_dump()
    original_steps = action.rollback_steps

    if reversibility in (allowed_with_rollback if has_rollback else allowed):
        validate_action_safety(action)
    else:
        with pytest.raises(ValueError, match=action.id):
            validate_action_safety(action)

    assert action.model_dump() == original
    assert action.rollback_steps is original_steps


@pytest.mark.parametrize("effort", list(EstimatedEffort))
def test_validate_action_safety_accepts_read_only_actions_at_any_effort(
    investigation, effort
):
    action = investigation.proposed_actions[0]
    action.estimated_effort = effort

    validate_action_safety(action)


def test_validate_investigation_checks_safety_of_every_action(
    investigation, evidence_sources, monkeypatch
):
    first = investigation.proposed_actions[0]
    second = first.model_copy(update={"id": "ACT-002"}, deep=True)
    investigation.proposed_actions.append(second)
    safety_validator = Mock(wraps=validate_action_safety)
    monkeypatch.setattr(
        investigation_validator, "validate_action_safety", safety_validator
    )

    validate_investigation(investigation, evidence_sources)

    assert safety_validator.call_args_list == [call(first), call(second)]


@pytest.mark.parametrize("index", [0, 1], ids=["first", "subsequent"])
def test_validate_investigation_rejects_unsafe_actions(
    investigation, evidence_sources, index
):
    first = investigation.proposed_actions[0]
    investigation.proposed_actions.append(
        first.model_copy(update={"id": "ACT-002"}, deep=True)
    )
    action = investigation.proposed_actions[index]
    action.reversibility = Reversibility.REVERSIBLE

    with pytest.raises(ValueError, match=action.id):
        validate_investigation(investigation, evidence_sources)


def test_validate_investigation_checks_hypothesis_references_before_action_safety(
    investigation, evidence_sources
):
    action = investigation.proposed_actions[0]
    action.hypothesis_ids = ["HYP-999"]
    action.reversibility = Reversibility.REVERSIBLE

    with pytest.raises(ValueError, match=r"^Invalid reference ID: HYP-999$"):
        validate_investigation(investigation, evidence_sources)


def test_validate_investigation_accepts_shared_uncited_security_sources(
    investigation, evidence_sources
):
    evidence_sources.append(evidence_sources[0].model_copy(update={"id": "LOG-003"}))
    assert all(
        ref.source_id != "LOG-003"
        for evidence in investigation.evidence
        for ref in evidence.source_references
    )
    finding = SecurityFinding(
        id=investigation.evidence[0].id,
        finding_type="other",
        description="Review the original logs.",
        severity="low",
        source_ids=["LOG-001", "LOG-003"],
    )
    investigation.security_findings = [
        finding,
        finding.model_copy(update={"id": "SEC-002"}),
    ]
    original = investigation.model_dump()
    original_sources = [source.model_dump() for source in evidence_sources]

    validate_investigation(investigation, evidence_sources)

    assert investigation.model_dump() == original
    assert [source.model_dump() for source in evidence_sources] == original_sources


@pytest.mark.parametrize("index", [0, 1], ids=["first", "subsequent"])
def test_validate_investigation_rejects_unknown_security_sources(
    investigation, evidence_sources, index
):
    finding = SecurityFinding(
        id="SEC-001",
        finding_type="other",
        description="Review original logs.",
        severity="low",
        source_ids=["LOG-001"],
    )
    investigation.security_findings = [
        finding,
        finding.model_copy(update={"id": "SEC-002"}, deep=True),
    ]
    investigation.security_findings[index].source_ids.append("LOG-999")
    original = investigation.model_dump()
    original_sources = [source.model_dump() for source in evidence_sources]

    with pytest.raises(ValueError, match=r"^Invalid reference ID: LOG-999$"):
        validate_investigation(investigation, evidence_sources)

    assert investigation.model_dump() == original
    assert [source.model_dump() for source in evidence_sources] == original_sources


def test_validate_investigation_rejects_duplicate_security_finding_ids(
    investigation, evidence_sources
):
    finding = SecurityFinding(
        id="SEC-001",
        finding_type="other",
        description="Review original logs.",
        severity="low",
        source_ids=["LOG-001"],
    )
    investigation.security_findings = [finding, finding.model_copy()]

    with pytest.raises(ValueError, match=r"^Duplicate entity IDs detected$"):
        validate_investigation(investigation, evidence_sources)
