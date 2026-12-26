import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, call

import httpx
import pytest

from evaluations.runner import runner
from evaluations.runner.artifacts import calculate_dataset_hash
from evaluations.runner.case_loader import load_cases
from evaluations.runner.models import CaseArtifact, EvaluationSummary, RunMetadata
from tests.test_evaluation_cases import VALID_CASE, write_case
from tests.test_evaluation_evaluator import CHECKS, make_execution
from tests.test_investigation_result import COMPLETE_INVESTIGATION

URL = "https://kaiops.test/api/v1/incidents/analyze"
START = datetime(2026, 12, 26, 20, 17, 42, tzinfo=UTC)
END = START + timedelta(seconds=2)
RUN_ID = "20261226-201742-abcdef"
COMMIT = "a" * 40


@pytest.fixture
def directories(tmp_path):
    cases = tmp_path / "cases"
    cases.mkdir()
    for filename, case_id in [("a.json", "T02"), ("b.json", "T01")]:
        write_case(cases / filename, case_id=case_id)
    return cases, tmp_path / "runs"


@pytest.fixture(autouse=True)
def git_metadata(monkeypatch):
    git = Mock(return_value=(COMMIT, True))
    monkeypatch.setattr(runner, "get_git_metadata", git)
    return git


@pytest.mark.asyncio
async def test_runner_composes_components_in_order(
    monkeypatch, directories, git_metadata
):
    cases_dir, runs_dir = directories
    cases = load_cases(cases_dir)
    executions = [
        make_execution(None, status_code=502).model_copy(update={"case_id": c.case_id})
        for c in cases
    ]
    evaluations = runner.evaluate_cases(cases, executions)
    summary = runner.summarize_evaluations(evaluations)
    metadata = runner.build_run_metadata(RUN_ID, START, END, URL, cases, COMMIT, True)
    client = AsyncMock(spec=httpx.AsyncClient)
    clock = Mock()
    clock.now.side_effect = [START, END]
    monkeypatch.setattr(runner, "datetime", clock)
    pipeline = Mock()
    pipeline.attach_mock(clock, "clock")
    pipeline.attach_mock(git_metadata, "git")
    for name, result in [
        ("load_cases", cases),
        ("generate_run_id", RUN_ID),
        ("execute_cases", executions),
        ("evaluate_cases", evaluations),
        ("summarize_evaluations", summary),
        ("build_run_metadata", metadata),
        ("write_run_artifacts", runs_dir / RUN_ID),
    ]:
        component = (
            AsyncMock(return_value=result)
            if name == "execute_cases"
            else Mock(return_value=result)
        )
        monkeypatch.setattr(runner, name, component)
        pipeline.attach_mock(component, name)

    directory = await runner.run_evaluation(client, cases_dir, runs_dir, URL)

    assert pipeline.mock_calls == [
        call.load_cases(cases_dir),
        call.git(),
        call.clock.now(UTC),
        call.generate_run_id(START),
        call.execute_cases(client=client, cases=cases, url=URL),
        call.evaluate_cases(cases, executions),
        call.summarize_evaluations(evaluations),
        call.clock.now(UTC),
        call.build_run_metadata(RUN_ID, START, END, URL, cases, COMMIT, True),
        call.write_run_artifacts(runs_dir, metadata, summary, executions, evaluations),
    ]
    runner.execute_cases.assert_awaited_once()
    assert directory == runs_dir / RUN_ID
    client.aclose.assert_not_awaited()
    client.__aexit__.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("outcomes", "passed", "failed", "skipped"),
    [
        ([200, 200], 2, 0, 0),
        ([502, 200], 1, 1, 1),
        ([None, 504], 0, 2, 2),
    ],
    ids=["successful", "mixed", "failed"],
)
async def test_runner_persists_results_after_one_attempt_per_case(
    directories, git_metadata, outcomes, passed, failed, skipped
):
    cases_dir, runs_dir = directories
    cases = load_cases(cases_dir)
    requests = []
    investigation = {
        **COMPLETE_INVESTIGATION,
        "evidence": [],
        "hypotheses": [],
        "proposed_actions": [],
    }
    body = json.dumps(
        {
            "service": VALID_CASE["request_payload"]["service"],
            "environment": "production",
            "investigation": investigation,
            "evidence_sources": [
                {"id": "LOG-001", "source_type": "log", "content": "Timeout"}
            ],
        }
    ).encode()

    def handle(request):
        status = outcomes[len(requests)]
        requests.append(request)
        if status is None:
            raise httpx.ConnectError("Synthetic failure", request=request)
        return httpx.Response(status, content=body if status == 200 else b"error")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        directory = await runner.run_evaluation(client, cases_dir, runs_dir, URL)
        assert not client.is_closed

    assert client.is_closed
    assert [(str(req.url), req.content) for req in requests] == [
        (URL, item.original_request_json.encode()) for item in cases
    ]
    git_metadata.assert_called_once_with()
    metadata = RunMetadata.model_validate_json(
        (directory / "metadata.json").read_bytes()
    )
    assert directory == runs_dir / metadata.run_id
    assert metadata.run_id.startswith(metadata.started_at.strftime("%Y%m%d-%H%M%S-"))
    assert metadata.started_at.tzinfo == metadata.finished_at.tzinfo == UTC
    assert metadata.started_at <= metadata.finished_at
    assert metadata.case_ids == ["T02", "T01"]
    assert metadata.target_url == URL
    assert (metadata.git_commit, metadata.git_dirty) == (COMMIT, True)
    assert metadata.dataset_hash == calculate_dataset_hash(cases)
    summary = EvaluationSummary.model_validate_json(
        (directory / "summary.json").read_bytes()
    )
    assert summary.total_cases == 2
    assert summary.http_success.model_dump() == {
        "passed": passed,
        "failed": failed,
        "skipped": 0,
    }
    for field in CHECKS[1:]:
        assert getattr(summary, field).model_dump() == {
            "passed": passed,
            "failed": 0,
            "skipped": skipped,
        }
    for case_id, status in zip(metadata.case_ids, outcomes, strict=True):
        artifact = CaseArtifact.model_validate_json(
            (directory / "cases" / f"{case_id}.json").read_bytes()
        )
        assert artifact.case_id == artifact.evaluation.case_id == case_id
        assert metadata.started_at <= artifact.started_at <= metadata.finished_at
        assert artifact.status_code == status
        assert artifact.evaluation.http_success is (status == 200)
        if status is None:
            assert artifact.transport_error == "connection_error"
            assert artifact.response_body_file is None
            assert not (directory / "cases" / f"{case_id}.response.bin").exists()
        else:
            assert artifact.transport_error is None
            assert artifact.response_body_file == f"{case_id}.response.bin"
            assert (directory / "cases" / artifact.response_body_file).read_bytes() == (
                body if status == 200 else b"error"
            )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stage",
    [
        "load_cases",
        "execute_cases",
        "evaluate_cases",
        "summarize_evaluations",
        "build_run_metadata",
        "write_run_artifacts",
    ],
)
async def test_runner_propagates_unexpected_errors_without_retry(
    monkeypatch, directories, stage
):
    failure = RuntimeError("Unexpected failure")
    component = (
        AsyncMock(side_effect=failure)
        if stage == "execute_cases"
        else Mock(side_effect=failure)
    )
    monkeypatch.setattr(runner, stage, component)
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(502, content=b"error")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(RuntimeError) as caught:
            await runner.run_evaluation(client, *directories, URL)
        assert not client.is_closed

    assert caught.value is failure
    assert component.call_count == 1
    assert len(requests) == (0 if stage in {"load_cases", "execute_cases"} else 2)
    assert not directories[1].exists()
