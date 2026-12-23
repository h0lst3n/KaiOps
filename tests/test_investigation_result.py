import json

import pytest
from pydantic import ValidationError

from engineering_ops_agent.schemas import (
    Evidence,
    Hypothesis,
    InvestigationResult,
    ProposedAction,
    Severity,
)

COMPLETE_INVESTIGATION = {
    "severity": "high",
    "summary": "Checkout requests timed out during database pool saturation.",
    "impact": "Some customers could not complete checkout.",
    "evidence": [
        {
            "id": "EVID-001",
            "observation": "The connection pool reached capacity before checkout timed out.",
            "source_references": [
                {"source_id": "LOG-001", "excerpt": "reached capacity"}
            ],
        },
    ],
    "hypotheses": [
        {
            "id": "HYP-001",
            "statement": "Connection pool saturation may have contributed to timeouts.",
            "rationale": "Pool saturation preceded the first recorded timeout.",
            "supporting_evidence_ids": ["EVID-001"],
            "contradicting_evidence_ids": [],
            "missing_evidence": ["Database connection count before the incident"],
            "confidence": "medium",
            "confidence_rationale": "Timing supports the hypothesis, with limited metrics.",
        },
    ],
    "proposed_actions": [
        {
            "id": "ACT-001",
            "description": "Review connection pool metrics.",
            "hypothesis_ids": ["HYP-001"],
            "rationale": "The metrics can help assess the timing of saturation.",
            "expected_outcome": "Determine whether saturation preceded the timeouts.",
            "risks": [],
            "preconditions": ["Read access to the metrics dashboard."],
            "verification_steps": ["Compare pool utilization with checkout latency."],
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


def test_investigation_result_validates_and_round_trips_nested_models():
    result = InvestigationResult.model_validate(COMPLETE_INVESTIGATION)

    assert isinstance(result.evidence[0], Evidence)
    assert isinstance(result.hypotheses[0], Hypothesis)
    assert isinstance(result.proposed_actions[0], ProposedAction)
    serialized = result.model_dump_json()
    assert json.loads(serialized) == COMPLETE_INVESTIGATION
    assert InvestigationResult.model_validate_json(serialized) == result


def test_investigation_result_accepts_empty_collections():
    payload = {
        **COMPLETE_INVESTIGATION,
        "evidence": [],
        "hypotheses": [],
        "proposed_actions": [],
        "limitations": [],
        "security_findings": [],
    }

    result = InvestigationResult.model_validate(payload)

    assert result.model_dump(mode="json") == payload


@pytest.mark.parametrize(
    ("severity", "expected"),
    [
        ("low", Severity.LOW),
        ("medium", Severity.MEDIUM),
        ("high", Severity.HIGH),
        ("critical", Severity.CRITICAL),
    ],
)
def test_investigation_result_accepts_supported_severities(severity, expected):
    result = InvestigationResult.model_validate(
        {**COMPLETE_INVESTIGATION, "severity": severity}
    )

    assert result.severity is expected


@pytest.mark.parametrize(
    ("field", "value", "location", "error_type"),
    [
        ("severity", "urgent", ("severity",), "enum"),
        ("summary", "", ("summary",), "string_too_short"),
        ("impact", "", ("impact",), "string_too_short"),
        ("limitations", [""], ("limitations", 0), "string_too_short"),
        ("unexpected", "extra value", ("unexpected",), "extra_forbidden"),
    ],
)
def test_investigation_result_rejects_invalid_fields(
    field, value, location, error_type
):
    with pytest.raises(ValidationError) as exc_info:
        InvestigationResult.model_validate({**COMPLETE_INVESTIGATION, field: value})

    (error,) = exc_info.value.errors()
    assert error["loc"] == location
    assert error["type"] == error_type


@pytest.mark.parametrize(
    "field",
    [
        "severity",
        "summary",
        "impact",
        "evidence",
        "hypotheses",
        "proposed_actions",
        "limitations",
        "security_findings",
    ],
)
def test_investigation_result_requires_all_fields(field):
    payload = COMPLETE_INVESTIGATION.copy()
    del payload[field]

    with pytest.raises(ValidationError) as exc_info:
        InvestigationResult.model_validate(payload)

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == "missing"


@pytest.mark.parametrize(
    ("collection", "field"),
    [
        ("evidence", "observation"),
        ("hypotheses", "statement"),
        ("proposed_actions", "description"),
    ],
)
def test_investigation_result_validates_nested_objects(collection, field):
    invalid_item = {**COMPLETE_INVESTIGATION[collection][0], field: ""}
    payload = {**COMPLETE_INVESTIGATION, collection: [invalid_item]}

    with pytest.raises(ValidationError) as exc_info:
        InvestigationResult.model_validate(payload)

    (error,) = exc_info.value.errors()
    assert error["loc"] == (collection, 0, field)
    assert error["type"] == "string_too_short"


def test_investigation_result_json_schema_references_nested_definitions():
    schema = InvestigationResult.model_json_schema()

    for collection, model_name in [
        ("evidence", "Evidence"),
        ("hypotheses", "Hypothesis"),
        ("proposed_actions", "ProposedAction"),
    ]:
        assert (
            schema["properties"][collection]["items"]["$ref"] == f"#/$defs/{model_name}"
        )
        assert schema["$defs"][model_name]["type"] == "object"


def test_investigation_result_schema_exposes_hypothesis_confidence():
    definitions = InvestigationResult.model_json_schema()["$defs"]
    hypothesis = definitions["Hypothesis"]
    assert {"confidence", "confidence_rationale"} <= set(hypothesis["required"])
    properties = hypothesis["properties"]
    assert properties["confidence"]["$ref"] == "#/$defs/HypothesisConfidence"
    assert properties["confidence_rationale"]["type"] == "string"
    assert properties["confidence_rationale"]["pattern"] == r"\S"
    confidence = definitions["HypothesisConfidence"]
    assert confidence["type"] == "string"
    assert set(confidence["enum"]) == {"high", "medium", "low", "insufficient_evidence"}


def test_investigation_result_schema_requires_new_proposed_action_fields():
    action = InvestigationResult.model_json_schema()["$defs"]["ProposedAction"]

    assert {"priority_rationale", "inaction_risks", "missing_context"} <= set(
        action["required"]
    )
