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
}


@pytest.mark.parametrize(
    "overrides",
    [{}, {"hypothesis_ids": [], "risks": [], "preconditions": []}],
    ids=["all-fields-populated", "allowed-empty-lists"],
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
