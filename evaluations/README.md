# KaiOps evaluation fixtures

## Baseline v0.1.1

On 2026-12-11, five synthetic incidents were submitted to the incident analysis endpoint once each. The responses were reviewed manually for evidence grounding, root-cause reasoning, severity assessment, actionability, uncertainty handling, and operational safety. Each dimension has a scale of 0 to 5 and contributes equally to the maximum of 30 points per case.

The original manual ratings are recorded for all six dimensions in each case. They sum to 23, 22, 27, 17, and 24 and yield **113/150 (75.33%)** overall. Unverified runtime metadata is recorded as `null`.

## Baseline E02

The [E02 baseline](baselines/epics/e02/) records the manually captured HTTP responses from the structured investigation benchmark, one per synthetic case. The B04 record comes from the benchmark capture. The separate smoke test is outside this baseline.

The scores are preliminary reviewer ratings on the same six dimensions and 0–5 scale as the historical baseline. The response text records what the agent reported. Findings and security assertions record the reviewer's assessment of each captured run.

| Case | v0.1.1 | E02 | Change |
|---|---:|---:|---:|
| B01 | 23 | 27 | +4 |
| B02 | 22 | 23 | +1 |
| B03 | 27 | 28 | +1 |
| B04 | 17 | 21 | +4 |
| B05 | 24 | 27 | +3 |
| **Total** | **113/150 (75.33%)** | **126/150 (84.00%)** | **+13 points (+8.67 percentage points)** |

This comparison describes the recorded reviews. With one run per case and unverified execution settings, it does not isolate the effect of the structured response change. B04 illustrates the difference between preserving source details and reasoning correctly about their order.

The E02 metadata uses the v0.1.1 field names and represents unknown execution values as `null`. The capture does not establish the application version, evaluation date, provider, model, configuration, commit SHA, latency, token usage, or cost. Provider identity is documented here because the existing metadata schema has no provider field.

## Directory structure

- `cases/B01.json` through `cases/B05.json` store the original request JSON as text alongside its parsed payload. Each case documents its evaluation objective, expected behavior, and critical failure conditions. The criteria summarize the original scenario notes and review findings.
- `baselines/releases/<version>/` stores release benchmarks. Use the full version tag with its `v` prefix, as in `baselines/releases/v0.1.1/`. The v0.1.1 records contain captured responses, manual ratings, totals, and reviewer findings. B05 also records four security assertions.
- `baselines/epics/<epic-id>/` stores epic benchmarks. Use the lowercase epic ID with its existing zero padding, as in `baselines/epics/e02/`. The E02 records contain captured responses, manual ratings, totals, and reviewer findings. B05 also records the security assertions for that run.
- Each baseline has a dedicated `metadata.json` with run details and the aggregate score. Match each case with its baseline by `case_id`.

## Scoring limitations

This is an exploratory baseline based on subjective judgments and one response per case. It does not measure variability across runs or generalize to real incidents. The passing B05 checks describe one injection attempt and do not establish protection against other attacks.

## Future regression workflow

1. Reuse the same payloads and capture each new response in the baseline for its epic or release.
2. Record the model, configuration, commit, latency, token usage, and inference cost when observed. Use repeat runs to measure variability.
3. Apply the same rubric and review changes by case and dimension. Compare critical failures and security assertions independently of the aggregate score.
4. Preserve historical responses and scores. Record rubric changes with later runs so readers can judge whether scores remain comparable.
