import runpy
import sys
from argparse import Namespace
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from evaluations.runner import cli
from evaluations.runner.models import EvaluationSummary
from tests.test_evaluation_evaluator import CHECKS, SUMMARY


def test_parse_args_defaults(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["runner"])

    assert cli.parse_args() == Namespace(
        url="http://localhost:8000/api/v1/incidents/analyze",
        cases_dir=Path("evaluations/cases"),
        runs_dir=Path("evaluations/runs"),
        timeout=120.0,
    )


def test_parse_args_overrides_and_converts_paths(monkeypatch, tmp_path):
    cases = tmp_path / "input cases"
    runs = tmp_path / "output"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "runner",
            "--url",
            "https://kaiops.test/analyze",
            "--cases-dir",
            str(cases),
            "--runs-dir",
            str(runs),
            "--timeout",
            "2.5",
        ],
    )

    assert cli.parse_args() == Namespace(
        url="https://kaiops.test/analyze", cases_dir=cases, runs_dir=runs, timeout=2.5
    )


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--timeout", "0"], "positive finite number"),
        (["--timeout", "-1"], "positive finite number"),
        (["--timeout", "inf"], "positive finite number"),
        (["--timeout=-inf"], "positive finite number"),
        (["--timeout", "NaN"], "positive finite number"),
        (["--timeout", "invalid"], "invalid float value"),
        (["--timeout"], "expected one argument"),
        (["--unknown"], "unrecognized arguments"),
        (["--url"], "expected one argument"),
    ],
)
def test_cli_rejects_bad_arguments_without_execution(
    monkeypatch, capsys, arguments, message
):
    monkeypatch.setattr(sys, "argv", ["runner", *arguments])
    run = AsyncMock()
    monkeypatch.setattr(cli, "run_evaluation", run)

    with pytest.raises(SystemExit) as error:
        cli.main()

    assert error.value.code == 2
    assert message in capsys.readouterr().err
    run.assert_not_called()


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_cli_help_exits_without_execution(monkeypatch, capsys, flag):
    monkeypatch.setattr(sys, "argv", ["runner", flag])
    run = AsyncMock()
    monkeypatch.setattr(cli, "run_evaluation", run)

    with pytest.raises(SystemExit) as error:
        cli.main()

    assert error.value.code == 0
    output = capsys.readouterr().out
    assert "KaiOps evaluation runner" in output
    for option in ("--url", "--cases-dir", "--runs-dir", "--timeout"):
        assert option in output
    run.assert_not_called()


@pytest.fixture
def cli_client(monkeypatch):
    def handle(request):
        pytest.fail("No network request expected")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    factory = Mock(return_value=client)
    monkeypatch.setattr(cli.httpx, "AsyncClient", factory)
    return client, factory


@pytest.mark.parametrize(
    ("field", "outcome"),
    [(None, None)]
    + [(field, outcome) for field in CHECKS for outcome in ("failed", "skipped")],
)
def test_cli_forwards_options_closes_client_and_reports_check_outcome(
    tmp_path, cli_client, monkeypatch, capsys, field, outcome
):
    client, factory = cli_client
    cases = tmp_path / "cases"
    runs = tmp_path / "runs"
    directory = runs / "test-run"
    directory.mkdir(parents=True)
    data = SUMMARY.copy()
    if field:
        data[field] = {
            "passed": 0,
            "failed": int(outcome == "failed"),
            "skipped": int(outcome == "skipped"),
        }
    summary = EvaluationSummary.model_validate(data)
    (directory / "summary.json").write_text(summary.model_dump_json(), encoding="utf-8")
    run = AsyncMock(return_value=directory)
    monkeypatch.setattr(cli, "run_evaluation", run)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "runner",
            "--url",
            "https://kaiops.test/analyze",
            "--cases-dir",
            str(cases),
            "--runs-dir",
            str(runs),
            "--timeout",
            "7.5",
        ],
    )

    assert cli.main() == (1 if field else 0)

    factory.assert_called_once_with(timeout=7.5)
    run.assert_awaited_once_with(
        client=client,
        cases_directory=cases,
        runs_directory=runs,
        target_url="https://kaiops.test/analyze",
    )
    assert client.is_closed
    output = capsys.readouterr()
    assert output.err == ""
    assert output.out.splitlines() == [
        "Evaluation completed: 1 cases",
        f"Artifacts: {directory}",
        "Evaluation failed" if field else "All deterministic checks passed",
    ]


def test_cli_closes_client_on_runner_exception(monkeypatch, cli_client):
    client, factory = cli_client
    monkeypatch.setattr(sys, "argv", ["runner"])
    failure = RuntimeError("Unexpected runner error")
    run = AsyncMock(side_effect=failure)
    monkeypatch.setattr(cli, "run_evaluation", run)

    with pytest.raises(RuntimeError) as error:
        cli.main()

    assert error.value is failure
    factory.assert_called_once_with(timeout=120.0)
    run.assert_awaited_once()
    assert client.is_closed


@pytest.mark.parametrize("exit_code", [0, 1])
def test_module_entry_point_propagates_exit_code(monkeypatch, exit_code):
    main = Mock(return_value=exit_code)
    monkeypatch.setattr(cli, "main", main)

    with pytest.raises(SystemExit) as error:
        runpy.run_module("evaluations.runner", run_name="__main__")

    assert error.value.code == exit_code
    main.assert_called_once_with()
