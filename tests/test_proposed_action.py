import json

import pytest
from pydantic import ValidationError

from engineering_ops_agent.schemas import ActionPriority, ActionType, ProposedAction

VALID_ACTION = {
    "id": "ACT-001",
    "description": "Review database connection pool metrics.",
    "hypothesis_ids": ["HYP-001"],
    "rationale": "Pool saturation was recorded before checkout timed out.",
    "expected_outcome": "Determine whether saturation preceded the timeouts.",
    "risks": ["The metrics may omit short saturation spikes."],
    "preconditions": ["Read access to the metrics dashboard."],
    "verification_steps": ["Compare pool utilization with checkout latency."],
    "action_type": "investigation",
    "priority": "planned",
    "priority_rationale": "Metrics can clarify the cause of the incident.",
    "inaction_risks": ["The cause may remain unknown."],
    "missing_context": ["Metrics from before the incident."],
    "execution_mode": "read_only",
    "reversibility": "not_applicable",
    "rollback_steps": [],
    "estimated_effort": "low",
    "effort_rationale": "Review existing metrics without changing configuration.",
}


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"hypothesis_ids": [], "risks": [], "preconditions": []},
        {"inaction_risks": [], "missing_context": []},
    ],
    ids=["all-fields-populated", "allowed-empty-lists", "empty-new-lists"],
)
def test_proposed_action_accepts_valid_payload(overrides):
    payload = {**VALID_ACTION, **overrides}

    action = ProposedAction.model_validate(payload)

    assert action.model_dump() == payload


@pytest.mark.parametrize(
    ("action_type", "expected_type"),
    [
        ("investigation", ActionType.INVESTIGATION),
        ("mitigation", ActionType.MITIGATION),
        ("remediation", ActionType.REMEDIATION),
        ("prevention", ActionType.PREVENTION),
    ],
)
@pytest.mark.parametrize(
    ("priority", "expected_priority"),
    [
        ("immediate", ActionPriority.IMMEDIATE),
        ("priority", ActionPriority.PRIORITY),
        ("planned", ActionPriority.PLANNED),
    ],
)
def test_proposed_action_accepts_and_serializes_every_type_priority_pair(
    action_type, expected_type, priority, expected_priority
):
    payload = {**VALID_ACTION, "action_type": action_type, "priority": priority}

    action = ProposedAction.model_validate(payload)

    assert action.action_type is expected_type
    assert action.priority is expected_priority
    assert json.loads(action.model_dump_json()) == payload


@pytest.mark.parametrize("field", ["action_type", "priority"])
@pytest.mark.parametrize(
    "value", ["unsupported", "", None], ids=["unsupported", "empty", "null"]
)
def test_proposed_action_rejects_invalid_enum_values(field, value):
    with pytest.raises(ValidationError) as exc_info:
        ProposedAction.model_validate({**VALID_ACTION, field: value})

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == "enum"


@pytest.mark.parametrize(
    ("field", "value", "location", "error_type"),
    [
        ("id", "", ("id",), "string_too_short"),
        ("description", "", ("description",), "string_too_short"),
        ("rationale", "", ("rationale",), "string_too_short"),
        ("expected_outcome", "", ("expected_outcome",), "string_too_short"),
        ("verification_steps", [], ("verification_steps",), "too_short"),
        ("hypothesis_ids", [""], ("hypothesis_ids", 0), "string_too_short"),
        ("risks", [""], ("risks", 0), "string_too_short"),
        ("preconditions", [""], ("preconditions", 0), "string_too_short"),
        ("verification_steps", [""], ("verification_steps", 0), "string_too_short"),
        ("unexpected", "extra value", ("unexpected",), "extra_forbidden"),
    ],
    ids=[
        "empty-id",
        "empty-description",
        "empty-rationale",
        "empty-expected-outcome",
        "no-verification-steps",
        "empty-hypothesis-id",
        "empty-risk",
        "empty-precondition",
        "empty-verification-step",
        "unexpected-field",
    ],
)
def test_proposed_action_rejects_invalid_fields(field, value, location, error_type):
    with pytest.raises(ValidationError) as exc_info:
        ProposedAction.model_validate({**VALID_ACTION, field: value})

    (error,) = exc_info.value.errors()
    assert error["loc"] == location
    assert error["type"] == error_type


@pytest.mark.parametrize(
    "field",
    [
        "id",
        "description",
        "hypothesis_ids",
        "rationale",
        "expected_outcome",
        "risks",
        "preconditions",
        "verification_steps",
        "action_type",
        "priority",
        "priority_rationale",
        "inaction_risks",
        "missing_context",
        "execution_mode",
        "reversibility",
        "rollback_steps",
        "estimated_effort",
        "effort_rationale",
    ],
)
def test_proposed_action_requires_all_fields(field: str):
    payload = VALID_ACTION.copy()
    del payload[field]

    with pytest.raises(ValidationError) as exc_info:
        ProposedAction.model_validate(payload)

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == "missing"


@pytest.mark.parametrize(
    ("field", "error_type"),
    [
        ("priority_rationale", "string_type"),
        ("inaction_risks", "list_type"),
        ("missing_context", "list_type"),
        ("execution_mode", "enum"),
        ("reversibility", "enum"),
        ("rollback_steps", "list_type"),
        ("estimated_effort", "enum"),
        ("effort_rationale", "string_type"),
    ],
)
def test_proposed_action_rejects_null_new_fields(field, error_type):
    with pytest.raises(ValidationError) as exc_info:
        ProposedAction.model_validate({**VALID_ACTION, field: None})

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == error_type


@pytest.mark.parametrize("value", ["", " \t\n\u00a0"])
@pytest.mark.parametrize("field", ["priority_rationale", "effort_rationale"])
def test_proposed_action_rejects_blank_rationale(value, field):
    with pytest.raises(ValidationError) as exc_info:
        ProposedAction.model_validate({**VALID_ACTION, field: value})

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == "string_pattern_mismatch"


@pytest.mark.parametrize(
    "field", ["inaction_risks", "missing_context", "rollback_steps"]
)
@pytest.mark.parametrize(
    ("value", "error_type"),
    [
        ("", "string_pattern_mismatch"),
        (" \t\n\u00a0", "string_pattern_mismatch"),
        (None, "string_type"),
        (42, "string_type"),
    ],
)
def test_proposed_action_rejects_invalid_new_list_items(field, value, error_type):
    with pytest.raises(ValidationError) as exc_info:
        ProposedAction.model_validate({**VALID_ACTION, field: ["Valid entry", value]})

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field, 1)
    assert error["type"] == error_type


def test_proposed_action_round_trips_new_fields_without_altering_text():
    payload = {
        **VALID_ACTION,
        "priority_rationale": "  Verify impact.\n\tMetrics indisponibles.  ",
        "inaction_risks": ["  Delayed recovery  ", "\tRepeated  failures\n"],
        "missing_context": ["  Métriques  ", "\tTraffic\nby region "],
        "execution_mode": "state_changing",
        "reversibility": "reversible",
        "estimated_effort": "medium",
        "rollback_steps": ["  Restore the previous configuration.\n"],
        "effort_rationale": "  Verify état.\n\tAllow time for review.  ",
    }

    action = ProposedAction.model_validate(payload)
    serialized = action.model_dump_json()

    assert action.model_dump(mode="json") == payload
    assert json.loads(serialized) == payload
    assert ProposedAction.model_validate_json(serialized) == action


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("execution_mode", "read_only"),
        ("execution_mode", "state_changing"),
        ("execution_mode", "unknown"),
        ("reversibility", "reversible"),
        ("reversibility", "irreversible"),
        ("reversibility", "not_applicable"),
        ("reversibility", "unknown"),
        ("estimated_effort", "high"),
        ("estimated_effort", "medium"),
        ("estimated_effort", "low"),
        ("estimated_effort", "unknown"),
    ],
)
def test_proposed_action_accepts_safety_enum_values(field, value):
    action = ProposedAction.model_validate({**VALID_ACTION, field: value})

    assert action.model_dump(mode="json")[field] == value


@pytest.mark.parametrize(
    "field", ["execution_mode", "reversibility", "estimated_effort"]
)
def test_proposed_action_rejects_unsupported_safety_enum_values(field):
    with pytest.raises(ValidationError) as exc_info:
        ProposedAction.model_validate({**VALID_ACTION, field: "unsupported"})

    (error,) = exc_info.value.errors()
    assert error["loc"] == (field,)
    assert error["type"] == "enum"
