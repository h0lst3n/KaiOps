import json
from copy import deepcopy
from unittest.mock import Mock

import pytest

from engineering_ops_agent.exceptions import SensitiveDataDetectedError
from engineering_ops_agent.services import dlp_service
from engineering_ops_agent.services.dlp_service import (
    contains_bearer_token,
    contains_credentials,
    contains_private_key,
    contains_sensitive_data,
    validate_sensitive_data,
    validate_sensitive_payload,
)


@pytest.mark.parametrize(
    "marker",
    [
        "-----BEGIN PRIVATE KEY-----",
        "-----BEGIN RSA PRIVATE KEY-----",
        "-----BEGIN EC PRIVATE KEY-----",
        "-----BEGIN OPENSSH PRIVATE KEY-----",
        "-----BEGIN ENCRYPTED PRIVATE KEY-----",
    ],
)
@pytest.mark.parametrize("multiline", [False, True])
def test_private_key_markers(marker, multiline):
    text = f"Log starts\n{marker}\nLog ends" if multiline else marker

    assert contains_private_key(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Normal checkout log",
        "-----BEGIN PUBLIC KEY-----",
        "-----BEGIN RSA PUBLIC KEY-----",
    ],
)
def test_private_key_detector_ignores_clean_text_and_public_keys(text):
    assert not contains_private_key(text)


@pytest.mark.parametrize(
    "text",
    [
        "Authorization: Bearer synthetic-only",
        '{"Authorization": "Bearer synthetic-only"}',
        "'AUTHORIZATION': 'bEaReR synthetic-only'",
        "authorization \t: \tBearer  \tAa09._~+/-==",
    ],
)
def test_bearer_detector_matches_supported_headers(text):
    assert contains_bearer_token(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Authorization: Bearer",
        '{"Authorization": "Bearer \t"}',
        "Authorization: Basic synthetic-only",
        "Bearer authentication failed",
    ],
)
def test_bearer_detector_ignores_unrelated_or_empty_headers(text):
    assert not contains_bearer_token(text)


@pytest.mark.parametrize(
    "name",
    [
        "password",
        "passwd",
        "apikey",
        "api_key",
        "api-key",
        "clientsecret",
        "client_secret",
        "client-secret",
        "accesstoken",
        "access_token",
        "access-token",
    ],
)
@pytest.mark.parametrize("separator", [":", "="])
def test_credential_detector_matches_configured_names(name, separator):
    assert contains_credentials(f"{name.upper()} \t{separator} \t'synthetic-only'")


def test_credential_detector_matches_json_log_entries():
    assert contains_credentials(
        json.dumps({"status": "failed", "client_secret": "synthetic-only"})
    )


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Password authentication failed",
        "counter=42",
        "password=",
        "passwd: \t",
        '{"api_key":""}',
        "client-secret = ''",
        "access_token: ;",
    ],
)
def test_credential_detector_ignores_clean_or_empty_assignments(text):
    assert not contains_credentials(text)


def test_credential_match_does_not_establish_that_a_value_is_a_real_secret():
    # Conservative matching treats placeholder text as a value.
    assert contains_credentials("password=[REDACTED]")


def test_detector_limitations_for_unlabeled_values_and_non_allowlisted_markers():
    # These are literal-pattern checks, without credential verification or broad format coverage.
    assert not contains_sensitive_data("synthetic-value-with-no-credential-label")
    assert not contains_private_key("-----BEGIN TEST KEY-----")


@pytest.mark.parametrize(
    "text",
    [
        "Log: -----BEGIN PRIVATE KEY-----",
        "Authorization: Bearer synthetic-only",
        "password=synthetic-only",
    ],
)
def test_each_detector_independently_blocks_and_hides_sensitive_content(text):
    assert contains_sensitive_data(text)

    with pytest.raises(SensitiveDataDetectedError) as error:
        validate_sensitive_data(text)

    assert str(error.value) == "Potential sensitive data detected"
    assert text not in str(error.value)
    assert "synthetic-only" not in str(error.value)


def test_combined_detection_short_circuits(monkeypatch):
    first = Mock(return_value=False)
    match = Mock(return_value=True)
    unused = Mock(side_effect=AssertionError("detector ran after a match"))
    monkeypatch.setattr(dlp_service, "SENSITIVE_DATA_DETECTORS", [first, match, unused])

    assert contains_sensitive_data("sample")
    first.assert_called_once_with("sample")
    match.assert_called_once_with("sample")
    unused.assert_not_called()


@pytest.mark.parametrize("text", ["", "Checkout requests timed out."])
def test_validate_sensitive_data_accepts_clean_text(text):
    validate_sensitive_data(text)


@pytest.mark.parametrize(
    "payload",
    [
        "Normal log",
        {},
        [],
        None,
        True,
        False,
        0,
        3.14,
        {42: ["Clean", {"nested": [None, False, {"value": 7}]}]},
    ],
)
def test_recursive_validation_accepts_clean_payload_without_mutation(payload):
    original = deepcopy(payload)

    validate_sensitive_payload(payload)

    assert payload == original


@pytest.mark.parametrize(
    "payload",
    [
        "password=synthetic-only",
        {"password=synthetic-only": "clean"},
        {"output": "password=synthetic-only"},
        ["password=synthetic-only"],
        {42: [{"details": [False, [{"password=synthetic-only": None}]]}]},
        {"nested": [[[{"result": "password=synthetic-only"}]]]},
    ],
)
def test_recursive_validation_blocks_sensitive_payload_without_mutation(payload):
    original = deepcopy(payload)

    with pytest.raises(
        SensitiveDataDetectedError, match=r"^Potential sensitive data detected$"
    ):
        validate_sensitive_payload(payload)

    assert payload == original


def test_recursive_validation_checks_decoded_json():
    raw = r'{"result":[{"detail":"passw\u006frd=synthetic-only"}]}'
    assert not contains_sensitive_data(raw)

    with pytest.raises(
        SensitiveDataDetectedError, match=r"^Potential sensitive data detected$"
    ):
        validate_sensitive_payload(json.loads(raw))
