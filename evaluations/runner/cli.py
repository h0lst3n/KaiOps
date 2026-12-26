import asyncio
import math
from argparse import ArgumentParser, Namespace
from pathlib import Path

import httpx

from evaluations.runner.models import EvaluationSummary
from evaluations.runner.runner import run_evaluation


def parse_args() -> Namespace:
    parser = ArgumentParser(description="KaiOps evaluation runner")

    parser.add_argument(
        "--url",
        type=str,
        default="http://localhost:8000/api/v1/incidents/analyze",
        help="Target API URL",
    )
    parser.add_argument(
        "--cases-dir",
        type=Path,
        default=Path("evaluations/cases"),
        help="Evaluation cases directory",
    )
    parser.add_argument(
        "--runs-dir",
        type=Path,
        default=Path("evaluations/runs"),
        help="Evaluation artifacts directory",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=120.0,
        help="HTTP request timeout in seconds",
    )

    args = parser.parse_args()

    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be a positive finite number")

    return args


async def run_cli(args: Namespace) -> int:
    async with httpx.AsyncClient(timeout=args.timeout) as client:
        run_directory = await run_evaluation(
            client=client,
            cases_directory=args.cases_dir,
            runs_directory=args.runs_dir,
            target_url=args.url,
        )

    summary = EvaluationSummary.model_validate_json(
        (run_directory / "summary.json").read_text(encoding="utf-8")
    )

    checks = [
        summary.http_success,
        summary.schema_valid,
        summary.request_identity_matches,
        summary.original_sources_preserved,
        summary.investigation_valid,
    ]

    print(f"Evaluation completed: {summary.total_cases} cases")
    print(f"Artifacts: {run_directory}")

    if any(check.failed > 0 or check.skipped > 0 for check in checks):
        print("Evaluation failed")
        return 1

    print("All deterministic checks passed")
    return 0


def main() -> int:
    args = parse_args()
    return asyncio.run(run_cli(args))
