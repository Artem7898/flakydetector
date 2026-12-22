"""HTTP request and response contracts, including documented error bodies."""

from typing import Literal

from pydantic import Field

from flakydetector.models.domain import AnalysisResponse as AnalysisResponse
from flakydetector.models.domain import ValueModel
from flakydetector.runtime.models import Attempt, ExecutionEvent, MonitorObservation


class AnalysisRequest(ValueModel):
    file_content: str = Field(min_length=1, max_length=1_000_000)
    file_path: str = "test_sample.py"
    log_content: str = Field(default="", max_length=1_000_000)
    use_ml_classifier: bool = False


class ErrorResponse(ValueModel):
    detail: str


class AnalysisError(ValueModel):
    detail: str | AnalysisResponse


class EventPage(ValueModel):
    events: tuple[ExecutionEvent, ...]
    next_cursor: int | None


class MonitorReport(ValueModel):
    schema_version: Literal["1"]
    observations: tuple[MonitorObservation, ...]
    attempts: tuple[Attempt, ...]
    scope: str


class DailyInvocations(ValueModel):
    date: str
    invocations: int
    failures: int
    failure_rate: float


class ReliabilityMetrics(ValueModel):
    schema_version: Literal["1"]
    population: str
    attempts: int
    runs: int
    invocations: int
    terminal_invocations: int
    ignored_or_incomplete: int
    first_attempt_failure_rate: float | None
    final_failure_rate: float | None
    pass_on_retry_count: int | None
    intermittent_outcome_rate: float | None
    comparable_test_count: int
    intermittent_test_count: int
    quarantine_count: int
    expired_quarantine_count: int
    quarantine_oldest_age_seconds: float | None
    median_time_to_triage_seconds: float | None
    median_time_to_fix_seconds: float | None
    unresolved_count: int
    oldest_unresolved_age_seconds: float | None
    static_finding_precision: float | None
    independently_reviewed_findings: int
    unknown_reviews: int
    daily: tuple[DailyInvocations, ...]
    limitations: tuple[str, ...]


class ChangePoint(ValueModel):
    nodeid: str
    status: Literal["exploratory_change"]
    before_rate: float
    after_rate: float
    window_end: str
    runs_per_window: int
    evidence_ids: tuple[str, ...]
    limitation: str


class RepositoryStats(ValueModel):
    metrics: ReliabilityMetrics
    change_points: tuple[ChangePoint, ...]
