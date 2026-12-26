from datetime import UTC, datetime
from pathlib import Path

import httpx

from evaluations.runner.artifacts import (
    build_run_metadata,
    generate_run_id,
    get_git_metadata,
    write_run_artifacts,
)
from evaluations.runner.case_loader import load_cases
from evaluations.runner.evaluator import evaluate_cases, summarize_evaluations
from evaluations.runner.http_runner import execute_cases


async def run_evaluation(
    client: httpx.AsyncClient,
    cases_directory: Path,
    runs_directory: Path,
    target_url: str,
) -> Path:
    cases = load_cases(cases_directory)
    git_commit, git_dirty = get_git_metadata()
    started_at = datetime.now(UTC)
    run_id = generate_run_id(started_at)

    executions = await execute_cases(client=client, cases=cases, url=target_url)
    evaluations = evaluate_cases(cases, executions)
    summary = summarize_evaluations(evaluations)
    finished_at = datetime.now(UTC)
    metadata = build_run_metadata(
        run_id, started_at, finished_at, target_url, cases, git_commit, git_dirty
    )
    return write_run_artifacts(
        runs_directory, metadata, summary, executions, evaluations
    )
