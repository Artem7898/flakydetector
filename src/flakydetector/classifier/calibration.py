"""Three explicit steps: freeze development, open the holdout, approve a reviewed copy."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from flakydetector.classifier.catboost_model import FlakyClassifier, ModelManifest
from flakydetector.classifier.probability import MIN_CLASS, Approval, Calibration, fit_mapping
from flakydetector.dataset.benchmark import (
    Sample,
    metrics,
    prepare_samples,
    reliability_bins,
    tabular_scores,
)
from flakydetector.intelligence.evaluation import Observation, check_splits, read_rows
from flakydetector.models.domain import ValueModel


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sidecar(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".json")


def partitions(rows: Sequence[Observation]) -> dict[str, list[Sample]]:
    snapshots = {row.case.identity: row.case for row in rows}
    check_splits(list(snapshots.values()))
    seen: dict[str, str] = {}
    partitions: dict[str, list[Sample]] = {}
    # Always-fail observations are counted separately, never stable negatives.
    eligible = [row for row in rows if row.record.observation != "observed_fail"]
    prepared = prepare_samples([row.record for row in eligible])
    for row, sample in zip(eligible, prepared, strict=True):
        split = row.case.split
        if seen.setdefault(sample.clone_hash, split) != split:
            raise ValueError("Template leakage across study partitions")
        partitions.setdefault(split, []).append(sample)
    if not partitions or any(
        {s.label for s in samples} != {0, 1} for samples in partitions.values()
    ):
        raise ValueError("Both outcomes are required in every partition")
    return partitions


def train(
    study: Path, candidate: Path, threshold: float, *, iterations: int = 500
) -> ModelManifest:
    if candidate.exists() or sidecar(candidate).exists() or not 0 < threshold < 1:
        raise ValueError("Use a new candidate path and a threshold strictly between zero and one")
    rows = read_rows(study, Observation)
    if any(row.case.split == "test" for row in rows):
        raise ValueError("Do not expose the holdout during training")
    splits = partitions(rows)
    if set(splits) != {"train", "validation", "calibration"}:
        raise ValueError("Need train, validation and calibration repositories")
    training, validation, calibration = splits["train"], splits["validation"], splits["calibration"]
    model = FlakyClassifier(threshold=threshold, iterations=iterations)
    model.train(
        [s.features for s in training],
        [s.label for s in training],
        [s.features for s in validation],
        [s.label for s in validation],
    )
    mapping = fit_mapping(
        [s.label for s in calibration], [model.predict_single(s.features)[1] for s in calibration]
    )
    model.save_model(
        candidate, dataset_sha256=checksum(study), evaluation="candidate", calibration=mapping
    )
    if model.manifest is None:
        raise ValueError("Missing candidate manifest")
    return model.manifest


def summarize(labels: list[int], scores: list[float], threshold: float) -> dict[str, Any]:
    details: dict[str, Any] = (
        dict(metrics(labels, scores, threshold=threshold))
        if set(labels) == {0, 1}
        else {"roc_auc": None, "average_precision": None, "n": len(labels), "threshold": threshold}
    )
    details.pop("brier_score_uncalibrated", None)
    details["brier"] = sum(
        (label - value) ** 2 for label, value in zip(labels, scores, strict=True)
    ) / len(labels)
    details["reliability_bins"] = reliability_bins(labels, scores)
    predicted = [label for label, score in zip(labels, scores, strict=True) if score >= threshold]
    details["precision"] = sum(predicted) / len(predicted) if predicted else None
    details["recall"] = sum(predicted) / sum(labels) if sum(labels) else None
    return details


class Assessment(ValueModel):
    candidate_sha256: str
    holdout_sha256: str
    first_attempt_cases: int
    always_failed_excluded: int
    threshold: float
    calibration: Calibration
    overall: dict[str, dict[str, Any]]
    by_repository: dict[str, dict[str, dict[str, Any]]]

    @property
    def eligible(self) -> bool:
        measured = self.overall["calibrated"]
        return (
            len(self.by_repository) >= 2
            and measured["positives"] >= MIN_CLASS
            and self.first_attempt_cases - measured["positives"] >= MIN_CLASS
            and (measured["precision"] or 0) >= 0.9
            and measured["recall"] >= 0.5
            and measured["brier"] <= self.overall["raw"]["brier"]
        )


def assess(study: Path, candidate: Path, holdout: Path) -> Assessment:
    model = FlakyClassifier()
    model.load_model(candidate, allow_demo=True)
    manifest = model.manifest
    if (
        not manifest
        or manifest.evaluation != "candidate"
        or not manifest.calibration
        or manifest.dataset_sha256 != checksum(study)
    ):
        raise ValueError("Wrong candidate or training data")
    rows = read_rows(holdout, Observation)
    if not rows or any(x.case.split != "test" for x in rows):
        raise ValueError("Only a later, held-out test population is accepted")
    development = read_rows(study, Observation)
    splits = partitions([*development, *rows])
    if "test" not in splits:
        raise ValueError("No eligible test examples")
    train_rows, test = splits["train"], splits["test"]
    predictions = [model.predict_single(s.features)[1] for s in test]
    scores = {
        "raw": predictions,
        "calibrated": [manifest.calibration.transform(p) for p in predictions],
        "rule": [s.rule_score for s in test],
        "constant": [sum(s.label for s in train_rows) / len(train_rows)] * len(test),
        "tree": tabular_scores(train_rows, test),
    }

    def stats(repo: str | None = None) -> dict[str, dict[str, Any]]:
        selected = [i for i, s in enumerate(test) if repo is None or s.repo == repo]
        labels = [test[i].label for i in selected]
        return {
            key: {
                **summarize(labels, [values[i] for i in selected], model.threshold),
                "positives": sum(labels),
            }
            for key, values in scores.items()
        }

    return Assessment(
        candidate_sha256=manifest.candidate_hash(),
        holdout_sha256=checksum(holdout),
        first_attempt_cases=len(test),
        always_failed_excluded=len(rows) - len(test),
        threshold=model.threshold,
        calibration=manifest.calibration,
        overall=stats(),
        by_repository={repo: stats(repo) for repo in sorted({s.repo for s in test})},
    )


def reliability_diagram(assessment: Assessment) -> str:
    """One dot per occupied score bin, with population sizes in the tooltip."""
    panels = [("Overall", assessment.overall), *assessment.by_repository.items()]
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 540 {360 * len(panels)}" font-family="sans-serif">',
        "<title>Held-out observed fraction against mean score by population</title>",
        '<rect width="100%" height="100%" fill="white"/>',
    ]
    for i, (name, results) in enumerate(panels):
        svg.extend(
            [
                f'<g transform="translate(60 {360 * i + 48})">',
                f'<text y="-24" font-weight="bold">{html.escape(name)}</text>',
                '<path d="M0 0 V250 H250" stroke="#333" fill="none"/>',
                '<path d="M0 250 L250 0" stroke="#888" stroke-dasharray="4 4"/>',
                '<text x="-16" y="252">0</text><text x="246" y="272">1</text>',
                '<text x="-16" y="5">1</text><text x="78" y="282">Mean score</text>',
                '<text transform="rotate(-90)" x="-196" y="-28">Observed fraction</text>',
            ]
        )
        for key, color, y in (("raw", "#b45309", 40), ("calibrated", "#1d4ed8", 72)):
            svg.append(f'<text x="290" y="{y}" fill="{color}">{key}</text>')
            for row in results[key]["reliability_bins"]:
                x = 250 * row["mean_score"]
                top = 250 * (1 - row["observed_fraction"])
                svg.append(
                    f'<circle cx="{x:.2f}" cy="{top:.2f}" r="5" fill="{color}" opacity=".75"><title>{key}, n={int(row["n"])}</title></circle>'
                )
        svg.append("</g>")
    return "\n".join([*svg, "</svg>"])


def approve(candidate: Path, report: Path, output: Path, expected_hash: str, reviewer: str) -> None:
    if output.exists() or sidecar(output).exists():
        raise ValueError("Approval cannot overwrite a deployment")
    data = report.read_bytes()
    assessment = Assessment.model_validate_json(data)
    manifest = ModelManifest.model_validate_json(sidecar(candidate).read_bytes())
    if (
        not assessment.eligible
        or assessment.candidate_sha256 != manifest.candidate_hash()
        or manifest.evaluation != "candidate"
        or manifest.calibration != assessment.calibration
        or manifest.threshold != assessment.threshold
        or manifest.artifact_sha256 != checksum(candidate)
        or hashlib.sha256(data).hexdigest() != expected_hash
    ):
        raise ValueError("Holdout gate failed or reviewed artifacts changed")
    approval = Approval(
        reviewer=reviewer, report_sha256=expected_hash, candidate_sha256=assessment.candidate_sha256
    )
    approved = manifest.model_copy(
        update={"approval": approval, "calibrated": True, "evaluation": "evaluated"}
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as stream:
        stream.write(candidate.read_bytes())
    with sidecar(output).open("x", encoding="utf-8") as target:
        target.write(approved.model_dump_json(indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("train", "evaluate", "approve"):
        sub = commands.add_parser(command)
        sub.add_argument("--candidate", type=Path, required=True)
        if command in {"train", "evaluate"}:
            sub.add_argument("--study", type=Path, required=True)
        if command == "train":
            sub.add_argument("--threshold", type=float, default=0.7)
        else:
            sub.add_argument("--report", type=Path, required=True)
            if command == "evaluate":
                sub.add_argument("--holdout", type=Path, required=True)
            else:
                sub.add_argument("--reviewer", required=True)
                sub.add_argument("--approve-report-sha256", required=True)
                sub.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "train":
            print(train(args.study, args.candidate, args.threshold).model_dump_json())
        elif args.command == "evaluate":
            result = assess(args.study, args.candidate, args.holdout)
            plot = args.report.with_suffix(args.report.suffix + ".svg")
            if plot.exists():
                raise ValueError("Choose a new report and reliability diagram path")
            with args.report.open("x", encoding="utf-8") as out:
                out.write(result.model_dump_json(indent=2) + "\n")
            with plot.open("x", encoding="utf-8") as chart:
                chart.write(reliability_diagram(result))
            print(json.dumps({"eligible": result.eligible, "sha256": checksum(args.report)}))
            if not result.eligible:
                raise SystemExit(1)
        else:
            approve(
                args.candidate, args.report, args.output, args.approve_report_sha256, args.reviewer
            )
    except (OSError, ValueError, ImportError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
