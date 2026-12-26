import json
import subprocess
from copy import deepcopy
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock, call
from uuid import UUID

import pytest
from pydantic import ValidationError

from evaluations.runner import artifacts
from evaluations.runner.evaluator import summarize_evaluations
from evaluations.runner.models import (
    CaseArtifact,
    CaseEvaluationResult,
    EvaluationCase,
    EvaluationSummary,
    RunMetadata,
)
from tests.test_evaluation_cases import VALID_CASE
from tests.test_evaluation_evaluator import DEPENDENT_CHECKS, PASSED, make_execution

START = datetime(2026, 3, 4, 5, 6, 7, 123456, tzinfo=UTC)
END = START + timedelta(seconds=10)
RUN_ID = "20260304-050607-abcdef"
URL = "https://kaiops.test/api/v1/incidents/analyze"
COMMIT = "a" * 40
METADATA = {
    "run_id": RUN_ID,
    "started_at": START,
    "finished_at": END,
    "target_url": URL,
    "git_commit": COMMIT,
    "git_dirty": False,
    "dataset_hash": "b" * 64,
    "case_ids": ["T01"],
}
ARTIFACT = {
    "case_id": "T01",
    "started_at": START,
    "latency_ms": 12.5,
    "status_code": 200,
    "transport_error": None,
    "response_body_file": "T01.response.bin",
    "evaluation": PASSED,
}
FAILED = {**PASSED, **DEPENDENT_CHECKS, "http_success": False, "schema_valid": None}


@pytest.mark.parametrize(
    ("model", "data"),
    [
        (RunMetadata, METADATA),
        (RunMetadata, {**METADATA, "git_commit": None, "git_dirty": None}),
        (CaseArtifact, ARTIFACT),
        (
            CaseArtifact,
            {
                **ARTIFACT,
                "latency_ms": 0,
                "status_code": None,
                "response_body_file": None,
                "transport_error": "timeout",
                "evaluation": FAILED,
            },
        ),
    ],
)
def test_artifact_models_preserve_timestamps_and_optional_values(model, data):
    instance = model.model_validate(data)
    if isinstance(instance, CaseArtifact):
        assert isinstance(instance.evaluation, CaseEvaluationResult)
    assert instance.model_dump() == data

    serialized = instance.model_dump_json()
    assert json.loads(serialized)["started_at"] == "2026-03-04T05:06:07.123456Z"
    assert model.model_validate_json(serialized) == instance


@pytest.mark.parametrize(
    ("model", "data", "field"),
    [
        (model, data, field)
        for model, data in [(RunMetadata, METADATA), (CaseArtifact, ARTIFACT)]
        for field in data
    ],
)
def test_artifact_models_require_every_field(model, data, field):
    payload = data.copy()
    del payload[field]

    with pytest.raises(ValidationError) as error:
        model.model_validate(payload)

    (detail,) = error.value.errors()
    assert detail["loc"] == (field,)
    assert detail["type"] == "missing"


@pytest.mark.parametrize(
    ("model", "data", "field", "value", "location"),
    [
        (RunMetadata, METADATA, "run_id", " ", ()),
        (RunMetadata, METADATA, "started_at", "invalid", ()),
        (RunMetadata, METADATA, "finished_at", None, ()),
        (RunMetadata, METADATA, "target_url", "", ()),
        (RunMetadata, METADATA, "git_commit", "\t", ()),
        (RunMetadata, METADATA, "git_dirty", "invalid", ()),
        (RunMetadata, METADATA, "dataset_hash", "", ()),
        (RunMetadata, METADATA, "case_ids", [], ()),
        (RunMetadata, METADATA, "case_ids", ["T01", " "], (1,)),
        (RunMetadata, METADATA, "extra", True, ()),
        (CaseArtifact, ARTIFACT, "case_id", "", ()),
        (CaseArtifact, ARTIFACT, "started_at", None, ()),
        (CaseArtifact, ARTIFACT, "latency_ms", -0.01, ()),
        (CaseArtifact, ARTIFACT, "status_code", "invalid", ()),
        (CaseArtifact, ARTIFACT, "transport_error", "invalid", ()),
        (CaseArtifact, ARTIFACT, "response_body_file", " ", ()),
        (CaseArtifact, ARTIFACT, "evaluation", None, ()),
        (
            CaseArtifact,
            ARTIFACT,
            "evaluation",
            {**PASSED, "http_success": None},
            ("http_success",),
        ),
        (CaseArtifact, ARTIFACT, "extra", True, ()),
    ],
)
def test_artifact_models_reject_invalid_values(model, data, field, value, location):
    with pytest.raises(ValidationError) as error:
        model.model_validate({**data, field: value})

    (detail,) = error.value.errors()
    assert detail["loc"] == (field, *location)


def test_generate_run_id_uses_provided_wall_time_and_uuid_prefix(monkeypatch):
    uuids = [
        UUID("abcdef00-1234-4321-8123-123456789abc"),
        UUID("01234500-1234-4321-8123-123456789abc"),
    ]
    monkeypatch.setattr(artifacts, "uuid4", Mock(side_effect=uuids))
    timestamp = START.astimezone(timezone(timedelta(hours=2)))

    assert artifacts.generate_run_id(timestamp) == "20260304-070607-abcdef"
    assert artifacts.generate_run_id(timestamp) == "20260304-070607-012345"


@pytest.fixture
def dataset():
    payload = {**VALID_CASE["request_payload"], "logs": ["Délai dépassé", "接続失敗"]}
    first = EvaluationCase.model_validate(
        {
            **VALID_CASE,
            "case_id": "T02",
            "request_payload": payload,
            "original_request_json": json.dumps(payload, ensure_ascii=False),
        }
    )
    return [first, EvaluationCase.model_validate(VALID_CASE)]


def expected_hash(cases):
    canonical = json.dumps(
        [item.model_dump(mode="json") for item in cases],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return sha256(canonical.encode("utf-8")).hexdigest()


def test_dataset_hash_matches_canonical_utf8_sha256_and_preserves_input(dataset):
    before = deepcopy(dataset)

    digest = artifacts.calculate_dataset_hash(dataset)

    assert digest == expected_hash(before)
    assert artifacts.calculate_dataset_hash(deepcopy(dataset)) == digest
    assert dataset == before


@pytest.mark.parametrize("change", ["request", "criteria", "order"])
def test_dataset_hash_changes_with_dataset_content_or_order(dataset, change):
    modified = deepcopy(dataset)
    if change == "request":
        modified[0].request_payload.logs.append("New timeout")
        modified[0].original_request_json = modified[
            0
        ].request_payload.model_dump_json()
    elif change == "criteria":
        modified[0].expected_behavior.append("Record the missing metrics.")
    else:
        modified.reverse()
    before = deepcopy((dataset, modified))

    assert artifacts.calculate_dataset_hash(
        dataset
    ) != artifacts.calculate_dataset_hash(modified)
    assert (dataset, modified) == before


GIT_CALLS = [
    call(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True),
    call(["git", "status", "--porcelain"], capture_output=True, text=True, check=True),
]


@pytest.mark.parametrize(
    ("status", "dirty"),
    [("", False), (" \n\t", False), (" M file.py\n", True), ("?? new.py\n", True)],
)
def test_get_git_metadata_trims_output_and_detects_changes(monkeypatch, status, dirty):
    run = Mock(side_effect=[Mock(stdout=f"  {COMMIT}\n"), Mock(stdout=status)])
    monkeypatch.setattr(artifacts.subprocess, "run", run)

    assert artifacts.get_git_metadata() == (COMMIT, dirty)
    assert run.call_args_list == GIT_CALLS


@pytest.mark.parametrize(
    ("failure", "index"),
    [
        (FileNotFoundError(), 0),
        (subprocess.CalledProcessError(1, "git"), 0),
        (subprocess.CalledProcessError(1, "git"), 1),
    ],
    ids=["missing-git", "rev-parse-failed", "status-failed"],
)
def test_get_git_metadata_handles_unavailable_git(monkeypatch, failure, index):
    run = Mock(side_effect=[Mock(stdout=COMMIT)] * index + [failure])
    monkeypatch.setattr(artifacts.subprocess, "run", run)

    assert artifacts.get_git_metadata() == (None, None)
    assert run.call_args_list == GIT_CALLS[: index + 1]


@pytest.mark.parametrize(("commit", "dirty"), [(COMMIT, True), (None, None)])
def test_build_run_metadata_preserves_every_field_and_case_order(
    monkeypatch, dataset, commit, dirty
):
    # Isolate field mapping from the separate dataset serialization tests.
    digest = Mock(return_value=expected_hash(dataset))
    monkeypatch.setattr(artifacts, "calculate_dataset_hash", digest)
    before = deepcopy(dataset)

    metadata = artifacts.build_run_metadata(
        RUN_ID, START, END, URL, dataset, commit, dirty
    )

    assert metadata.model_dump() == {
        **METADATA,
        "git_commit": commit,
        "git_dirty": dirty,
        "dataset_hash": expected_hash(before),
        "case_ids": ["T02", "T01"],
    }
    digest.assert_called_once_with(dataset)
    assert dataset == before


def test_build_run_metadata_hashes_dataset_without_mocking(dataset):
    metadata = artifacts.build_run_metadata(
        RUN_ID, START, END, URL, dataset, None, None
    )

    assert metadata.dataset_hash == expected_hash(dataset)


def test_write_json_uses_utf8_two_spaces_and_one_final_newline(tmp_path):
    path = tmp_path / "metadata.json"
    data = {**METADATA, "case_ids": ["Té"], "git_commit": None, "git_dirty": None}
    metadata = RunMetadata.model_validate(data)

    artifacts.write_json(path, metadata)

    raw = path.read_bytes()
    assert (
        raw
        == (
            json.dumps(metadata.model_dump(mode="json"), indent=2, ensure_ascii=False)
            + "\n"
        ).encode()
    )
    assert RunMetadata.model_validate_json(raw) == metadata


def test_write_json_propagates_filesystem_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        artifacts.write_json(
            tmp_path / "missing" / "data.json", RunMetadata(**METADATA)
        )


def test_create_run_directory_creates_parents_and_protects_existing_files(tmp_path):
    root = tmp_path / "nested" / "runs"

    directory = artifacts.create_run_directory(root, RUN_ID)

    assert directory == root / RUN_ID
    assert list(directory.iterdir()) == [directory / "cases"]
    assert (directory / "cases").is_dir()
    existing = directory / "cases" / "T01.response.bin"
    existing.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        artifacts.create_run_directory(root, RUN_ID)
    assert existing.read_bytes() == b"existing"


@pytest.mark.parametrize(
    "run_id",
    [
        "",
        " ",
        ".",
        "..",
        "../outside",
        "nested/../../outside",
        r"..\outside",
        "nested/run",
        "run\n",
        "absolute",
    ],
    ids=[
        "empty",
        "blank",
        "current",
        "parent",
        "traversal",
        "nested-traversal",
        "backslash",
        "nested-path",
        "newline",
        "absolute",
    ],
)
@pytest.mark.parametrize("entry_point", ["create-directory", "write-run"])
def test_invalid_run_id_creates_no_directories(tmp_path, run_data, run_id, entry_point):
    root = tmp_path / "runs"
    if run_id == "absolute":
        run_id = str(tmp_path / "outside")
    before = set(tmp_path.rglob("*"))

    with pytest.raises(ValueError, match="Invalid run ID"):
        if entry_point == "create-directory":
            artifacts.create_run_directory(root, run_id)
        else:
            metadata, summary, executions, evaluations = run_data
            # Exercise the filesystem guard independently of model validation.
            metadata = metadata.model_copy(update={"run_id": run_id})
            artifacts.write_run_artifacts(
                root, metadata, summary, executions, evaluations
            )

    assert set(tmp_path.rglob("*")) == before
    assert not root.exists()
    assert not (tmp_path / "outside").exists()


def test_create_run_directory_propagates_filesystem_error(tmp_path):
    root = tmp_path / "runs"
    root.write_bytes(b"existing")
    with pytest.raises(OSError):
        artifacts.create_run_directory(root, RUN_ID)
    assert root.read_bytes() == b"existing"


@pytest.mark.parametrize(
    ("body", "status", "error", "checks"),
    [
        (b'{ "ok": true }\n', 200, None, PASSED),
        (b"{", 200, None, {**PASSED, **DEPENDENT_CHECKS, "schema_valid": False}),
        (b"\x00\xff\x80", 502, None, FAILED),
        (b"", 504, None, FAILED),
        (None, 200, None, {**PASSED, **DEPENDENT_CHECKS, "schema_valid": False}),
        (None, None, "timeout", FAILED),
        (None, None, "connection_error", FAILED),
        (None, None, "request_error", FAILED),
    ],
    ids=[
        "success",
        "malformed-json",
        "binary",
        "empty",
        "absent",
        "timeout",
        "connection",
        "request",
    ],
)
def test_write_case_artifact_preserves_exact_bytes_and_metadata(
    tmp_path, body, status, error, checks
):
    execution = make_execution(body, status_code=status, transport_error=error)
    evaluation = CaseEvaluationResult(**checks)
    before = deepcopy((execution, evaluation))

    artifacts.write_case_artifact(tmp_path, execution, evaluation)

    path = tmp_path / "T01.json"
    saved = CaseArtifact.model_validate_json(path.read_bytes())
    filename = "T01.response.bin" if body is not None else None
    assert saved.model_dump() == {
        **ARTIFACT,
        "started_at": execution.started_at,
        "status_code": status,
        "transport_error": error,
        "response_body_file": filename,
        "evaluation": checks,
    }
    expected_files = {path}
    if filename is not None:
        assert not Path(saved.response_body_file).is_absolute()
        assert (tmp_path / filename).read_bytes() == body
        expected_files.add(tmp_path / filename)
    assert set(tmp_path.iterdir()) == expected_files
    assert (execution, evaluation) == before


def test_write_case_artifact_rejects_mismatched_ids_before_writing(tmp_path):
    execution = make_execution(b"body")
    evaluation = CaseEvaluationResult(**{**PASSED, "case_id": "T02"})

    with pytest.raises(ValueError, match="Execution case mismatch ID"):
        artifacts.write_case_artifact(tmp_path, execution, evaluation)

    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "case_id",
    ["..", "../outside", "a/b", r"a\b", "/absolute", "a.json", "T 01", "é", "T01\n"],
)
def test_write_case_artifact_rejects_unsafe_ids(tmp_path, case_id):
    directory = tmp_path / "cases"
    directory.mkdir()
    execution = make_execution(b"body").model_copy(update={"case_id": case_id})
    evaluation = CaseEvaluationResult(**{**PASSED, "case_id": case_id})

    with pytest.raises(ValueError, match="Invalid case ID"):
        artifacts.write_case_artifact(directory, execution, evaluation)

    assert list(tmp_path.rglob("*")) == [directory]


def test_write_case_artifact_propagates_missing_directory(tmp_path):
    with pytest.raises(FileNotFoundError):
        artifacts.write_case_artifact(
            tmp_path / "missing",
            make_execution(b"body"),
            CaseEvaluationResult(**PASSED),
        )


@pytest.fixture
def run_data():
    ids = ["T03", "T01", "T02"]
    metadata = RunMetadata(**{**METADATA, "case_ids": ids})
    executions = [
        make_execution(b'{"ok":true}').model_copy(update={"case_id": ids[0]}),
        make_execution(b"bad gateway", status_code=502),
        make_execution(None, status_code=None, transport_error="timeout").model_copy(
            update={"case_id": ids[2]}
        ),
    ]
    evaluations = [
        CaseEvaluationResult(**{**checks, "case_id": case_id})
        for case_id, checks in zip(ids, [PASSED, FAILED, FAILED], strict=True)
    ]
    return metadata, summarize_evaluations(evaluations), executions, evaluations


def test_write_run_artifacts_preserves_order_and_mixed_results(
    tmp_path, run_data, monkeypatch
):
    metadata, summary, executions, evaluations = run_data
    before = deepcopy(run_data)
    writer = Mock(wraps=artifacts.write_case_artifact)
    monkeypatch.setattr(artifacts, "write_case_artifact", writer)

    directory = artifacts.write_run_artifacts(tmp_path, *run_data)

    assert directory == tmp_path / RUN_ID
    assert {
        path.relative_to(directory).as_posix() for path in directory.rglob("*")
    } == {
        "metadata.json",
        "summary.json",
        "cases",
        "cases/T03.json",
        "cases/T03.response.bin",
        "cases/T01.json",
        "cases/T01.response.bin",
        "cases/T02.json",
    }
    assert (
        RunMetadata.model_validate_json((directory / "metadata.json").read_bytes())
        == metadata
    )
    assert (
        EvaluationSummary.model_validate_json((directory / "summary.json").read_bytes())
        == summary
    )
    assert writer.call_args_list == [
        call(directory / "cases", execution, evaluation)
        for execution, evaluation in zip(executions, evaluations, strict=True)
    ]
    for execution, evaluation in zip(executions, evaluations, strict=True):
        saved = CaseArtifact.model_validate_json(
            (directory / "cases" / f"{execution.case_id}.json").read_bytes()
        )
        assert saved.case_id == execution.case_id
        assert saved.evaluation == evaluation
        assert saved.status_code == execution.status_code
        assert saved.transport_error == execution.transport_error
        assert saved.started_at == execution.started_at
        assert saved.latency_ms == execution.latency_ms
        if execution.response_body is None:
            assert saved.response_body_file is None
        else:
            assert saved.response_body_file == f"{execution.case_id}.response.bin"
            assert (
                directory / "cases" / saved.response_body_file
            ).read_bytes() == execution.response_body
    assert run_data == before


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("short-executions", "Executions mismatch"),
        ("short-evaluations", "Executions mismatch"),
        ("short-metadata", "Metadata mismatch"),
        ("execution-id", "Metadata mismatch"),
        ("evaluation-id", "Metadata mismatch"),
        ("reverse-executions", "Metadata mismatch"),
        ("reverse-evaluations", "Metadata mismatch"),
        ("reverse-metadata", "Metadata mismatch"),
        ("summary-count", "Summary mismatch"),
    ],
)
def test_write_run_artifacts_rejects_inconsistent_inputs_before_creating_directory(
    tmp_path, run_data, change, message
):
    metadata, summary, executions, evaluations = run_data
    if change == "short-executions":
        executions.pop()
    elif change == "short-evaluations":
        evaluations.pop()
    elif change == "short-metadata":
        metadata.case_ids.pop()
    elif change == "execution-id":
        executions[1].case_id = "T99"
    elif change == "evaluation-id":
        evaluations[1].case_id = "T99"
    elif change == "reverse-executions":
        executions.reverse()
    elif change == "reverse-evaluations":
        evaluations.reverse()
    elif change == "reverse-metadata":
        metadata.case_ids.reverse()
    else:
        summary.total_cases += 1
    before = deepcopy(run_data)

    with pytest.raises(ValueError, match=message):
        artifacts.write_run_artifacts(tmp_path, *run_data)

    assert not (tmp_path / RUN_ID).exists()
    assert run_data == before


def test_write_run_artifacts_protects_existing_run(tmp_path, run_data):
    directory = artifacts.write_run_artifacts(tmp_path, *run_data)
    before = {
        path: path.read_bytes() for path in directory.rglob("*") if path.is_file()
    }
    run_data[2][0].response_body = b"replacement"

    with pytest.raises(FileExistsError):
        artifacts.write_run_artifacts(tmp_path, *run_data)

    assert {
        path: path.read_bytes() for path in directory.rglob("*") if path.is_file()
    } == before


@pytest.mark.parametrize("operation", ["write_text", "write_bytes"])
def test_write_run_artifacts_propagates_filesystem_failures(
    tmp_path, run_data, monkeypatch, operation
):
    error = PermissionError("Synthetic write failure")
    monkeypatch.setattr(Path, operation, Mock(side_effect=error))

    with pytest.raises(PermissionError) as caught:
        artifacts.write_run_artifacts(tmp_path, *run_data)

    assert caught.value is error


def test_write_run_artifacts_rejects_duplicate_ids_before_overwriting_files(
    tmp_path, run_data
):
    metadata, _, executions, evaluations = run_data
    metadata.case_ids[1] = metadata.case_ids[0]
    executions[1].case_id = metadata.case_ids[0]
    evaluations[1].case_id = metadata.case_ids[0]

    with pytest.raises(ValueError):
        artifacts.write_run_artifacts(tmp_path, *run_data)

    assert not (tmp_path / RUN_ID).exists()


def test_write_run_artifacts_rejects_unsafe_later_id_before_partial_write(
    tmp_path, run_data
):
    metadata, _, executions, evaluations = run_data
    metadata.case_ids[-1] = executions[-1].case_id = evaluations[-1].case_id = (
        "../outside"
    )

    with pytest.raises(ValueError, match="Invalid case ID"):
        artifacts.write_run_artifacts(tmp_path, *run_data)

    assert not (tmp_path / RUN_ID).exists()
    assert not (tmp_path / "outside.json").exists()


def test_generated_runs_are_excluded_by_repository_gitignore():
    gitignore = Path(__file__).resolve().parents[1] / ".gitignore"

    assert "/evaluations/runs/" in gitignore.read_text(encoding="utf-8").splitlines()
