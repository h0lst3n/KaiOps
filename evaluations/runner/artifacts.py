import json
import re
import subprocess
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel

from evaluations.runner.models import (
    CaseArtifact,
    CaseEvaluationResult,
    CaseExecutionResult,
    EvaluationCase,
    EvaluationSummary,
    RunMetadata,
)


def generate_run_id(started_at: datetime) -> str:
    identifier = uuid4().hex[:6]
    formatted_time = started_at.strftime("%Y%m%d-%H%M%S")

    return f"{formatted_time}-{identifier}"


def calculate_dataset_hash(cases: list[EvaluationCase]) -> str:
    serialized = json.dumps(
        [case.model_dump(mode="json") for case in cases],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    return sha256(serialized.encode("utf-8")).hexdigest()


def get_git_metadata() -> tuple[str | None, bool | None]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        )

        status = subprocess.run(
            ["git", "status", "--porcelain"], capture_output=True, text=True, check=True
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return (None, None)
    else:
        return (commit.stdout.strip(), bool(status.stdout.strip()))


def build_run_metadata(
    run_id: str,
    started_at: datetime,
    finished_at: datetime,
    target_url: str,
    cases: list[EvaluationCase],
    git_commit: str | None,
    git_dirty: bool | None,
) -> RunMetadata:
    return RunMetadata(
        run_id=run_id,
        started_at=started_at,
        finished_at=finished_at,
        target_url=target_url,
        git_commit=git_commit,
        git_dirty=git_dirty,
        dataset_hash=calculate_dataset_hash(cases),
        case_ids=[case.case_id for case in cases],
    )


def write_json(path: Path, model: BaseModel) -> None:
    model_str = f"{model.model_dump_json(indent=2)}\n"

    path.write_text(model_str, encoding="utf-8")


def create_run_directory(runs_directory: Path, run_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
        raise ValueError(f"Invalid run ID: {run_id}")

    run_directory = runs_directory / run_id
    run_directory.mkdir(parents=True, exist_ok=False)
    (run_directory / "cases").mkdir()

    return run_directory


def write_case_artifact(
    cases_directory: Path,
    execution: CaseExecutionResult,
    evaluation: CaseEvaluationResult,
) -> None:
    if execution.case_id != evaluation.case_id:
        raise ValueError(f"Execution case mismatch ID: {execution.case_id}")

    if not re.fullmatch(r"[A-Za-z0-9_-]+", execution.case_id):
        raise ValueError(f"Invalid case ID: {execution.case_id}")

    response_body_file = None

    if execution.response_body is not None:
        filename = cases_directory / f"{execution.case_id}.response.bin"
        filename.write_bytes(execution.response_body)
        response_body_file = filename.name

    artifact = CaseArtifact(
        case_id=execution.case_id,
        started_at=execution.started_at,
        latency_ms=execution.latency_ms,
        transport_error=execution.transport_error,
        response_body_file=response_body_file,
        evaluation=evaluation,
        status_code=execution.status_code,
    )

    write_json(cases_directory / f"{execution.case_id}.json", artifact)


def write_run_artifacts(
    runs_directory: Path,
    metadata: RunMetadata,
    summary: EvaluationSummary,
    executions: list[CaseExecutionResult],
    evaluations: list[CaseEvaluationResult],
) -> Path:
    if len(executions) != len(evaluations):
        raise ValueError("Executions mismatch")
    execution_case_ids = [execution.case_id for execution in executions]
    evaluation_case_ids = [evaluation.case_id for evaluation in evaluations]

    if (
        execution_case_ids != metadata.case_ids
        or evaluation_case_ids != metadata.case_ids
    ):
        raise ValueError("Metadata mismatch")

    if summary.total_cases != len(execution_case_ids):
        raise ValueError("Summary mismatch")

    if len(set(execution_case_ids)) != len(execution_case_ids):
        raise ValueError("Duplicate case IDs")

    for case_id in execution_case_ids:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", case_id):
            raise ValueError(f"Invalid case ID: {case_id}")

    run_directory = create_run_directory(runs_directory, metadata.run_id)

    write_json(run_directory / "metadata.json", metadata)
    write_json(run_directory / "summary.json", summary)

    for execution, evaluation in zip(executions, evaluations):
        write_case_artifact(run_directory / "cases", execution, evaluation)

    return run_directory
