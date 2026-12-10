# Changelog

## v0.1.1

- Updated the GitHub Actions workflow to pin `setup-uv` v10.4.2, which bundles the SHA-256 checksum for uv 0.13.12 on Linux x86_64. CI continues to require checksum verification.

## v0.1.0

Initial public release.

- Added a FastAPI incident analysis endpoint and a health endpoint that reports application version and environment.
- Added a provider-independent LLM interface and an OpenAI Responses API adapter with strict structured output.
- Added incident prompt construction, schema validation, response integrity checks, and public HTTP error mapping.
- Added a shared OpenAI client lifecycle with startup credential validation and shutdown cleanup.
- Added pytest coverage for request validation, structured output, provider errors, and the application lifecycle. The test suite uses mocked SDK calls.
- Added Python 3.12 CI with uv, setup documentation, a synthetic incident example, and the Apache License 2.0.
