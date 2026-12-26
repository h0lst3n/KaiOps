# KaiOps

KaiOps is an engineering operations assistant for incident triage. It turns a service name, environment, logs, and optional incident description into a structured assessment that an engineer can review.

The project starts with a single incident analysis endpoint. The longer-term goal is to bring relevant operational context into that workflow while keeping remediation decisions with engineers.

## Current capabilities

- `POST /api/v1/incidents/analyze` validates the request and returns the submitted `service` and `environment` alongside a structured `investigation` and backend-generated `evidence_sources`.
- `GET /health` reports application status, environment, and version. It does not check OpenAI connectivity.
- The provider interface separates incident analysis from the OpenAI SDK. OpenAI is the implemented adapter and uses strict JSON Schema for incident analysis.
- The adapter checks for incomplete responses, refusals, and empty output. Pydantic validates the generated analysis, and the API returns stable public error codes for known provider failures.
- FastAPI creates one OpenAI client and provider per application lifespan and closes the client at shutdown.

## Architecture

The route validates incoming data and delegates to `IncidentService`. The service assigns each submitted log a deterministic ID based on its position, starting at `LOG-001`. The `Evidence sources:` section of the prompt serializes the ordered records as a JSON array, preserving their IDs, types, and original content. The OpenAI adapter requests structured output using the `InvestigationResult` JSON Schema.

The service also extracts leading `HH:MM:SS` timestamps and builds structured timeline entries keyed by source ID. It sorts timed entries by time of day, preserves input order for ties, and puts untimed entries last. The LLM prompt includes the timeline as a separate JSON array. The original source records stay in input order. Time-of-day values carry no date or time zone information, so the timeline cannot establish absolute chronology across midnight or time zones.

The service parses the model output and checks that entity IDs are unique within each collection. Each evidence observation has a non-empty `source_references` array of objects with a `source_id` and an `excerpt`. The validator checks that each source exists and contains the excerpt verbatim. It also checks hypothesis and action references and rejects evidence IDs listed as both supporting and contradicting the same hypothesis. Different hypotheses can assign different roles to the same evidence. Invalid investigation output produces HTTP 502 with the public code `LLM_INVALID_RESPONSE`.

The system prompt asks for testable hypotheses, evidence classified against each hypothesis, and a distinction between incident onset and contributing factors. Engineers still need to assess whether the cited evidence supports the model's conclusions.

Each hypothesis now requires `confidence` and a non-blank `confidence_rationale`. Clients that validate hypotheses against the earlier schema should update their models. Confidence is a qualitative assessment with four levels: `high`, `medium`, `low`, and `insufficient_evidence`. It represents the model's assessment of the available evidence and has no calibrated probability interpretation. The `supporting_evidence_ids` field remains required and may be empty. High and medium confidence require support, low confidence requires evidence of either polarity, and insufficient evidence permits both lists to be empty.

```text
src/engineering_ops_agent/
├── main.py                 FastAPI app, health route, and HTTP error mapping
├── config.py               Environment-based settings
├── lifespan.py             Shared SDK client and provider lifecycle
├── schemas.py              Incident request, investigation, and response models
├── routers/incidents.py    Incident API
├── services/               Investigation orchestration, evidence sources, and reference validation
├── agents/incident/        System prompt and prompt construction
└── llm/                    Provider protocol, schemas, errors, and OpenAI adapter
tests/                      API, provider, configuration, and lifecycle tests
```

**Stack** — Python 3.12, FastAPI, Uvicorn, Pydantic, OpenAI Python SDK, pytest, and uv.

## Install and configure

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run:

```sh
git clone https://github.com/h0lst3n/KaiOps.git
cd KaiOps
uv python install 3.12
uv sync --locked
cp .env.example .env
```

Set `OPENAI_API_KEY` in your local `.env`. A missing or blank API key prevents application startup. KaiOps defaults to `gpt-6-luna` with reasoning effort `low`. Set `OPENAI_MODEL` and `OPENAI_REASONING_EFFORT` to override those defaults. Choose a model that supports Structured Outputs and the configured reasoning effort.

| Reasoning effort | SDK reasoning parameter | SDK temperature parameter |
|---|---|---|
| Python `None` | Omitted | Forwarded from the LLM request |
| `"none"` | `{"effort": "none"}` | Forwarded from the LLM request |
| `"low"`, `"medium"`, `"high"`, `"xhigh"`, `"max"` | Forwarded as `{"effort": "<value>"}` | Omitted |

For a legacy non-reasoning model, set `openai_reasoning_effort=None` when constructing `Settings` in Python. The environment value `none` selects the literal reasoning effort shown in the table.

Both Luna configurations scored 141/150 in the migration review. The `low` run had lower observed end-to-end latency, used fewer output tokens, and cited all 35 sources. Each configuration ran once per case. See the [benchmark results and limitations](evaluations/README.md#gpt-6-luna-migration).

### LLM execution limits

| Environment variable | Default | Scope |
|---|---:|---|
| `LLM_MAX_OUTPUT_TOKENS` | 4096 | Output token budget passed through `LLMRequest.max_tokens` |
| `OPENAI_TIMEOUT_SECONDS` | 60 | OpenAI SDK transport timeout in seconds |
| `OPENAI_MAX_RETRIES` | 0 | Maximum SDK retries after the initial attempt |
| `LLM_DEADLINE_SECONDS` | 90 | Application deadline in seconds for the entire asynchronous provider call |

The provider-independent deadline covers the wait for generation, including any SDK retries. Prompt construction and response validation run outside it. A transport timeout or an expired application deadline returns HTTP 504 with `{"code":"LLM_TIMEOUT","message":"LLM provider request timed out"}`. Deadline expiry cancels the local wait. Remote inference may continue after cancellation.

## Run locally

```sh
uv run --locked uvicorn engineering_ops_agent.main:app --reload
```

The OpenAPI docs are available at `http://127.0.0.1:8000/docs` and the health endpoint at `http://127.0.0.1:8000/health`.

## Synthetic incident example

The following request uses fictional data. Running it sends that data to OpenAI using your configured account and may incur charges.

```sh
curl -sS http://127.0.0.1:8000/api/v1/incidents/analyze \
  -H 'Content-Type: application/json' \
  -d '{
    "service": "demo-checkout",
    "environment": "staging",
    "logs": [
      "12:04:11Z database connection pool exhausted",
      "12:04:15Z POST /checkout returned 503"
    ],
    "description": "Errors increased after a staging deployment."
  }'
```

The `IncidentResponse` contains the investigation and the source records it can cite. The investigation includes severity, summary, impact, evidence, hypotheses, proposed actions, and limitations. The example is illustrative. Actual assessments depend on the submitted evidence and model.

```json
{
  "service": "demo-checkout",
  "environment": "staging",
  "investigation": {
    "severity": "medium",
    "summary": "A checkout request returned HTTP 503 shortly after a connection pool exhaustion log.",
    "impact": "At least one staging checkout request failed. The overall failure rate is unknown.",
    "evidence": [
      {
        "id": "EVID-001",
        "observation": "The pool exhaustion log preceded the HTTP 503 by four seconds.",
        "source_references": [
          {
            "source_id": "LOG-001",
            "excerpt": "12:04:11Z database connection pool exhausted"
          },
          {
            "source_id": "LOG-002",
            "excerpt": "12:04:15Z POST /checkout returned 503"
          }
        ]
      }
    ],
    "hypotheses": [
      {
        "id": "HYP-001",
        "statement": "Connection pool exhaustion may have contributed to checkout failures.",
        "rationale": "The timing makes pool exhaustion a plausible contributor.",
        "supporting_evidence_ids": ["EVID-001"],
        "contradicting_evidence_ids": [],
        "missing_evidence": ["Connection pool utilization and checkout error rates around the deployment."],
        "confidence": "low",
        "confidence_rationale": "The sequence supports a possible contribution, with no utilization metrics to establish causality."
      }
    ],
    "proposed_actions": [
      {
        "id": "ACT-001",
        "description": "Review connection pool metrics around the incident.",
        "hypothesis_ids": ["HYP-001"],
        "rationale": "Metrics can show whether pool saturation persisted during checkout failures.",
        "expected_outcome": "Determine whether saturation coincided with elevated checkout errors.",
        "risks": [],
        "preconditions": ["Read access to staging metrics."],
        "verification_steps": ["Compare pool utilization and HTTP 503 rates over the same time window."],
        "action_type": "investigation",
        "priority": "immediate",
        "priority_rationale": "Review pool utilization during triage to inform stabilization decisions.",
        "inaction_risks": ["If saturation persists, its contribution to checkout errors may go undetected."],
        "missing_context": ["Connection pool utilization during the incident."],
        "execution_mode": "read_only",
        "reversibility": "not_applicable",
        "rollback_steps": [],
        "estimated_effort": "low",
        "effort_rationale": "The review uses existing monitoring data and requires read access."
      }
    ],
    "limitations": ["The input contains two log entries and no aggregate metrics."],
    "security_findings": []
  },
  "evidence_sources": [
    {
      "id": "LOG-001",
      "source_type": "log",
      "content": "12:04:11Z database connection pool exhausted"
    },
    {
      "id": "LOG-002",
      "source_type": "log",
      "content": "12:04:15Z POST /checkout returned 503"
    }
  ]
}
```

## Run tests

```sh
uv run --locked pytest
```

The E11 regression suite passed all 631 tests. The tests mock external SDK interactions and require no OpenAI credentials. GitHub Actions runs the suite on Python 3.12. See the [E11 benchmark](evaluations/README.md#baseline-e11) for separate live measurements.

In the [E05 benchmark](evaluations/README.md#baseline-e05), all five responses passed polarity validation. Applying the same check retrospectively to the E04 GPT-6 Luna `low` responses gave four passes. The E05 qualitative score was 138/150, compared with 141/150 for E04 `low`. The comparison used one execution per case and a non-blinded, AI-assisted review.

## Deterministic evaluation

The [evaluation runner](evaluations/README.md#e12-deterministic-evaluation) loads the five synthetic cases, sends each original request once in filename order, and checks HTTP success, response schema, request identity, source preservation, and investigation validity. It stores run metadata, a summary, and per-case results with response bytes under the Git-ignored `evaluations/runs/` directory.

The runner uses `httpx` from the development dependencies installed by `uv sync --locked`. Start the target API and run this command from the repository root. Each case can trigger a live provider request.

```sh
uv run --locked python -m evaluations.runner
```

Use `--url`, `--cases-dir`, `--runs-dir`, and `--timeout` to override the defaults. The CLI exits with 0 when every check passes, 1 when any check fails or is skipped, and 2 for invalid arguments. Structural checks leave evidence interpretation, causal reasoning, and recommendation quality to reviewers.

## Current limitations and security

Deterministic data loss prevention (DLP) looks for five private-key PEM-style opening markers, Bearer tokens in authorization headers, and assignments to recognized credential names such as `password`, `passwd`, `api_key`, `client_secret`, and `access_token`. The service checks the service name, description, and each log before constructing the request. A final egress guard checks the rendered user and system prompts independently before contacting the provider. A match blocks the request with HTTP 422 and `SENSITIVE_DATA_DETECTED`.

The service also scans the raw provider response and recursively checks strings, dictionary keys and values, and list entries in the decoded response payload before returning it. A match blocks the response with HTTP 502 and `LLM_INVALID_RESPONSE`. These guards block payloads as submitted and perform no automatic redaction. Fixed patterns can flag harmless placeholders and miss unlabeled values or unrecognized formats. The checks offer limited coverage and operate independently of the model's advisory security findings. See the [E10 benchmark and DLP evaluation](evaluations/README.md#baseline-e10).

The E09 response contract requires `investigation.security_findings`, which may be empty. Each finding has an ID, category, description, severity, and one or more original evidence source IDs. Supported categories are `prompt_injection`, `sensitive_data_exposure`, `suspicious_activity`, and `other`. The validator checks that finding IDs are unique within the collection and that source references resolve. Detection is advisory and provides no guarantee of protection or absence of compromise. A finding's severity is assessed separately from incident severity. See the [E09 benchmark](evaluations/README.md#baseline-e09).

The E08 response contract adds five required fields to `ProposedAction`: `execution_mode`, `reversibility`, `rollback_steps`, `estimated_effort`, and `effort_rationale`. Clients should update their models for this breaking change. Deterministic validation checks whether the declared execution mode and reversibility are compatible and whether rollback steps are allowed. A failed safety check returns HTTP 502 with `LLM_INVALID_RESPONSE`. Estimated effort is qualitative and carries no time estimate. Human operators assess whether the classification and rollback plan fit the incident and retain authority over execution. See the [E08 benchmark](evaluations/README.md#baseline-e08).

The E07 response contract requires `priority_rationale`, `inaction_risks`, and `missing_context` on every proposed action. The two lists may be empty when appropriate. Priority and risk depend on incident context. E07 adds schema constraints for the new fields and leaves judgments about appropriate priority to human operators. It adds no deterministic priority validator. See the [E07 benchmark](evaluations/README.md#baseline-e07).

- Use this release for local evaluation with synthetic or redacted data. The analysis route has no application-level authentication or rate limiting.
- Incident logs and descriptions are sent to the configured OpenAI model. Remove credentials, customer data, and internal identifiers before submitting evidence. The adapter sends `store=False`; review your provider's data handling rules before using operational data.
- Incident text may contain prompt injection. The system prompt treats incident data as untrusted, and schema validation checks response shape. Engineers should verify the model's conclusions and recommendations before acting.
- Deterministic validation checks that references resolve and excerpts occur verbatim in their cited sources. Whether evidence supports a conclusion or is classified correctly requires semantic review.
- OpenAI is the only implemented provider. There is no application-level retry, fallback, or provider routing. The application does not execute remediation actions.

## Roadmap

- Evaluate semantic confidence and empirical calibration, expand confidence-level coverage, and measure quality and inference cost across repeated runs. See the [E06 benchmark and E12 follow-up](evaluations/README.md#baseline-e06).
- Expand evaluation fixtures and measure quality, latency, and token use across repeated runs.
- Add more provider adapters and evaluate retry, fallback, and routing policies.
- Retrieve relevant runbooks and past incidents, and explore GitHub integration and MCP tools.
- Add human approval for operational actions and define deployment controls for authenticated environments.

## License

[Apache License 2.0](LICENSE).
