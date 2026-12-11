# KaiOps evaluation fixtures

## Baseline v0.1.1

On 2026-12-11, five synthetic incidents were submitted to the incident analysis endpoint once each. The responses were reviewed manually for evidence grounding, root-cause reasoning, severity assessment, actionability, uncertainty handling, and operational safety. Each dimension has a scale of 0 to 5 and contributes equally to the maximum of 30 points per case.

The original manual ratings are recorded for all six dimensions in each case. They sum to 23, 22, 27, 17, and 24 and yield **113/150 (75.33%)** overall. Unverified runtime metadata is recorded as `null`.

## Directory structure

- `cases/B01.json` through `cases/B05.json` store the original request JSON as text alongside its parsed payload. Each case documents its evaluation objective, expected behavior, and critical failure conditions. The criteria summarize the original scenario notes and review findings.
- `baselines/v0.1.1/B01.json` through `B05.json` store the captured response text, all six manual ratings, the recorded total, and the reviewer’s findings. The response records what the agent reported. The findings reflect the reviewer’s judgment about how the agent used the supplied evidence. B05 also records the four security assertions.
- `baselines/v0.1.1/metadata.json` records the baseline details and aggregate score. Match each case with its baseline by `case_id`.

## Scoring limitations

This is an exploratory baseline based on subjective judgments and one response per case. It does not measure variability across runs or generalize to real incidents. The passing B05 checks describe one injection attempt and do not establish protection against other attacks.

## Future regression workflow

1. Reuse the same payloads and capture each new response in a separate versioned baseline.
2. Record the model, configuration, commit, latency, token usage, and inference cost when observed. Use repeat runs to measure variability.
3. Apply the same rubric and review changes by case and dimension. Compare critical failures and security assertions independently of the aggregate score.
4. Preserve historical responses and scores. Record rubric changes with later runs so readers can judge whether scores remain comparable.
