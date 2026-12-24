import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class EvaluationDataError(RuntimeError):
    pass


@dataclass(frozen=True)
class EvaluationRunInfo:
    directory_name: str
    summary: dict[str, Any]


@dataclass(frozen=True)
class EvaluationRunData:
    info: EvaluationRunInfo
    results: list[dict[str, str]]
    failures: list[dict[str, Any]]
    component_confusion_matrix: dict[str, dict[str, int]]
    failure_type_confusion_matrix: dict[str, dict[str, int]]


@dataclass(frozen=True)
class EvaluationCatalog:
    runs: list[EvaluationRunInfo]
    warnings: list[str]


class EvaluationRepository:
    _RUN_PATTERN = re.compile(r"^run_[A-Za-z0-9_-]+$")

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def catalog(self) -> EvaluationCatalog:
        if not self._root.is_dir():
            return EvaluationCatalog(runs=[], warnings=["Evaluation results directory is missing."])
        runs: list[EvaluationRunInfo] = []
        warnings: list[str] = []
        for path in sorted(
            self._root.glob("run_*"), key=lambda item: item.stat().st_mtime, reverse=True
        ):
            if not path.is_dir() or not self._RUN_PATTERN.fullmatch(path.name):
                continue
            try:
                summary = self._read_json(path / "summary.json")
                if "accuracy" in summary and "full_diagnosis_accuracy" not in summary:
                    # Pre-Phase-E artifacts use incompatible labels and matrices.
                    continue
                self._validate_summary(summary)
                runs.append(EvaluationRunInfo(path.name, summary))
            except EvaluationDataError:
                warnings.append(f"Skipped malformed evaluation run: {path.name}")
        return EvaluationCatalog(runs=runs, warnings=warnings)

    def load_run(self, directory_name: str) -> EvaluationRunData:
        if not self._RUN_PATTERN.fullmatch(directory_name):
            raise EvaluationDataError("Invalid evaluation run identifier")
        run_path = (self._root / directory_name).resolve()
        if not run_path.is_relative_to(self._root) or not run_path.is_dir():
            raise EvaluationDataError("Evaluation run is unavailable")
        summary = self._read_json(run_path / "summary.json")
        self._validate_summary(summary)
        failures = self._read_json(run_path / "failures.json")
        component_matrix = self._read_json(run_path / "component_confusion_matrix.json")
        failure_matrix = self._read_json(run_path / "failure_type_confusion_matrix.json")
        if (
            not isinstance(failures, list)
            or not isinstance(component_matrix, dict)
            or not isinstance(failure_matrix, dict)
        ):
            raise EvaluationDataError("Evaluation artifacts are malformed")
        results_path = run_path / "results.csv"
        try:
            with results_path.open(encoding="utf-8", newline="") as handle:
                results = list(csv.DictReader(handle))
        except OSError as exc:
            raise EvaluationDataError("Evaluation CSV is unavailable") from exc
        return EvaluationRunData(
            info=EvaluationRunInfo(directory_name, summary),
            results=results,
            failures=failures,
            component_confusion_matrix=component_matrix,
            failure_type_confusion_matrix=failure_matrix,
        )

    def latest_comparison(self) -> dict[str, Any] | None:
        if not self._root.is_dir():
            return None
        candidates = sorted(
            self._root.glob("comparison_*/rag_comparison.json"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            comparison = self._read_json(candidates[0])
            if isinstance(comparison.get("metrics"), dict):
                return comparison
            raise EvaluationDataError("RAG comparison output is malformed")
        return None

    @staticmethod
    def _validate_summary(summary: dict[str, Any]) -> None:
        required = {
            "run_id",
            "rag_enabled",
            "total_scenarios",
            "component_accuracy",
            "failure_type_accuracy",
            "full_diagnosis_accuracy",
        }
        if not required.issubset(summary):
            raise EvaluationDataError("Evaluation summary is malformed")

    @staticmethod
    def _read_json(path: Path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            raise EvaluationDataError(f"Unable to read {path.name}") from exc
