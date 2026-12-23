import re
from collections.abc import Callable

from engineering_ops_agent.exceptions import SensitiveDataDetectedError

PRIVATE_KEY_STRINGS = [
    "-----BEGIN PRIVATE KEY-----",
    "-----BEGIN RSA PRIVATE KEY-----",
    "-----BEGIN EC PRIVATE KEY-----",
    "-----BEGIN OPENSSH PRIVATE KEY-----",
    "-----BEGIN ENCRYPTED PRIVATE KEY-----",
]

BEARER_MATCHER = r"""\bAuthorization["']?\s*:\s*["']?Bearer[ \t]+[A-Za-z0-9._~+/-]+=*"""

CREDENTIALS_MATCHER = r"""\b(?:password|passwd|api[_-]?key|client[_-]?secret|access[_-]?token)["']?\s*[:=]\s*["']?[^\s"',;}\]]+"""


def contains_private_key(content: str) -> bool:
    return any(key in content for key in PRIVATE_KEY_STRINGS)


def contains_bearer_token(content: str) -> bool:
    return (
        re.search(
            BEARER_MATCHER,
            content,
            flags=re.IGNORECASE,
        )
        is not None
    )


def contains_credentials(content: str) -> bool:
    return (
        re.search(
            CREDENTIALS_MATCHER,
            content,
            flags=re.IGNORECASE,
        )
        is not None
    )


SENSITIVE_DATA_DETECTORS: list[Callable[[str], bool]] = [
    contains_private_key,
    contains_bearer_token,
    contains_credentials,
]


def contains_sensitive_data(content: str) -> bool:
    return any(detector(content) for detector in SENSITIVE_DATA_DETECTORS)


def validate_sensitive_data(content: str) -> None:
    if contains_sensitive_data(content):
        raise SensitiveDataDetectedError("Potential sensitive data detected")


def validate_sensitive_payload(payload: object) -> None:
    if isinstance(payload, str):
        validate_sensitive_data(payload)
    elif isinstance(payload, dict):
        for key, value in payload.items():
            validate_sensitive_payload(key)
            validate_sensitive_payload(value)
    elif isinstance(payload, list):
        for item in payload:
            validate_sensitive_payload(item)
