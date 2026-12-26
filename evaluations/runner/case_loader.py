import json
from pathlib import Path

from evaluations.runner.models import EvaluationCase


def load_cases(directory: Path) -> list[EvaluationCase]:
    if directory.is_dir():
        files = sorted(directory.glob("*.json"))
        cases_list: list[EvaluationCase] = []
        seen_ids: set[str] = set()

        for file in files:
            if not file.is_file():
                raise ValueError(f"{file.name} is not a file")
            case = load_case(file)

            if case.case_id in seen_ids:
                raise ValueError(f"Duplicate case ID: {case.case_id}")

            cases_list.append(case)
            seen_ids.add(case.case_id)

        if not cases_list:
            raise ValueError("No evaluation cases found")

        return cases_list

    else:
        raise ValueError(f"{directory} is not directory")


def load_case(path: Path) -> EvaluationCase:
    case_content = json.loads(path.read_text(encoding="utf-8"))
    evaluation_case = EvaluationCase.model_validate(case_content)
    original_request = json.loads(evaluation_case.original_request_json)

    if original_request != case_content["request_payload"]:
        raise ValueError(f"Request payload mismatch in {evaluation_case.case_id}")

    return evaluation_case
