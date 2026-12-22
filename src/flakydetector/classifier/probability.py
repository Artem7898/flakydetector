"""Frozen score-to-probability map fitted on a dedicated calibration population."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from importlib import import_module
from typing import Literal, Protocol, cast

from pydantic import Field

from flakydetector.models.domain import ValueModel

MIN_CLASS = 20


class Calibration(ValueModel):
    method: Literal["logistic-on-score-v1"] = "logistic-on-score-v1"
    slope: float = Field(gt=0, allow_inf_nan=False)
    intercept: float = Field(allow_inf_nan=False)
    positives: int = Field(ge=MIN_CLASS)
    negatives: int = Field(ge=MIN_CLASS)
    population: Literal["mixed vs all-pass, distinct first attempts"] = (
        "mixed vs all-pass, distinct first attempts"
    )

    def transform(self, score: float) -> float:
        if not 0 <= score <= 1:
            raise ValueError("Expected a finite score in [0, 1]")
        z = max(-500.0, min(500.0, self.slope * score + self.intercept))
        return 1 / (1 + math.exp(-z))


class Approval(ValueModel):
    reviewer: str = Field(pattern=r"^\S{1,128}$")
    report_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    candidate_sha256: str = Field(pattern="^[a-f0-9]{64}$")


class Logistic(Protocol):
    coef_: Sequence[Sequence[float]]
    intercept_: Sequence[float]

    def fit(self, x: list[list[float]], y: list[int]) -> object: ...


def fit_mapping(labels: Sequence[int], scores: Sequence[float]) -> Calibration:
    if (
        set(labels) != {0, 1}
        or min(labels.count(0), labels.count(1)) < MIN_CLASS
        or len(labels) != len(scores)
        or len(set(scores)) < 2
        or not all(0 <= p <= 1 for p in scores)
    ):
        raise ValueError(
            "Calibration requires at least 20 cases per class and distinct valid scores"
        )
    factory = cast(
        Callable[..., Logistic], import_module("sklearn.linear_model").LogisticRegression
    )
    model = factory(random_state=42)
    model.fit([[p] for p in scores], list(labels))
    return Calibration(
        slope=float(model.coef_[0][0]),
        intercept=float(model.intercept_[0]),
        positives=labels.count(1),
        negatives=labels.count(0),
    )
