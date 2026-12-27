from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator


class PeriodPreset(str, Enum):
    DAY = "day"
    WEEK = "week"
    CUSTOM = "custom"


class AnalyzerType(str, Enum):
    OLLAMA = "ollama"
    DEMO = "demo"


class OverallStatus(str, Enum):
    NORMAL = "normal"
    ATTENTION = "attention"
    CRITICAL = "critical"
    INSUFFICIENT_DATA = "insufficient_data"


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ExecutionStatus(str, Enum):
    COMPLETED = "completed"
    FAILED = "failed"


class PeriodSelection(BaseModel):
    period_preset: PeriodPreset = PeriodPreset.DAY
    custom_start: datetime | None = None
    custom_end: datetime | None = None

    @model_validator(mode="after")
    def validate_custom_period(self):
        if self.period_preset == PeriodPreset.CUSTOM:
            if self.custom_start is None or self.custom_end is None:
                raise ValueError("Для произвольного периода укажите начало и окончание")
            start = self.custom_start
            end = self.custom_end
            if start.tzinfo is None:
                start = start.astimezone()
            if end.tzinfo is None:
                end = end.astimezone()
            if start >= end:
                raise ValueError("Начало периода должно быть раньше окончания")
        return self


class Settings(PeriodSelection):
    levels: list[Literal[1, 2, 3]] = Field(default_factory=lambda: [1, 2, 3])
    max_events: int = Field(default=5000, ge=1, le=100_000)
    max_groups: int = Field(default=100, ge=1, le=1000)
    max_message_chars: int = Field(default=1000, ge=100, le=10_000)
    max_analysis_chars: int = Field(default=60_000, ge=1000, le=500_000)
    report_retention_days: int = Field(default=30, ge=0, le=3650)
    ollama_host: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3.5:9b"
    ollama_timeout: float = Field(default=120, ge=5, le=1800)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator("levels")
    @classmethod
    def validate_levels(cls, value: list[int]) -> list[int]:
        if not value:
            raise ValueError("Выберите хотя бы один уровень событий")
        return sorted(set(value))

    @field_validator("ollama_host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("URL Ollama должен начинаться с http:// или https://")
        if parsed.username or parsed.password:
            raise ValueError("Не указывайте учётные данные в URL Ollama")
        return value

    @field_validator("ollama_model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Укажите модель Ollama")
        return value


class AnalysisRequest(PeriodSelection):
    analyzer: AnalyzerType = AnalyzerType.OLLAMA


class ApiKeyPayload(BaseModel):
    api_key: str = Field(min_length=1, max_length=4096)

    @field_validator("api_key")
    @classmethod
    def strip_key(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("API-ключ не может быть пустым")
        return value


class EventRecord(BaseModel):
    timestamp: datetime
    level: int
    level_name: str
    provider: str
    event_id: int
    record_id: int | None = None
    message: str = ""
    log_name: str = "System"


class CollectionBatch(BaseModel):
    events: list[EventRecord] = Field(default_factory=list)
    limit_reached: bool = False


class ProviderCount(BaseModel):
    provider: str
    count: int


class EventGroup(BaseModel):
    provider: str
    event_id: int
    level: int
    level_name: str
    message_template: str
    count: int
    first_seen: datetime
    last_seen: datetime


class EventStats(BaseModel):
    total_events: int = 0
    critical_count: int = 0
    error_count: int = 0
    warning_count: int = 0
    unique_groups: int = 0
    top_providers: list[ProviderCount] = Field(default_factory=list)


class PreparedEvents(BaseModel):
    period_start: datetime
    period_end: datetime
    stats: EventStats
    groups: list[EventGroup] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class EvidenceReference(BaseModel):
    provider: str
    event_id: int


class ModelProblem(BaseModel):
    title: str
    severity: Literal["critical", "error", "warning", "info"]
    description: str
    evidence: list[EvidenceReference] = Field(default_factory=list)
    possible_causes: list[str] = Field(default_factory=list)
    recommended_checks: list[str] = Field(default_factory=list)


class ModelAnalysis(BaseModel):
    status: OverallStatus
    summary: str
    problems: list[ModelProblem] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class Evidence(BaseModel):
    provider: str
    event_id: int
    count: int = Field(ge=0)
    first_seen: datetime
    last_seen: datetime


class Problem(BaseModel):
    title: str
    severity: Literal["critical", "error", "warning", "info"]
    description: str
    evidence: list[Evidence] = Field(default_factory=list)
    possible_causes: list[str] = Field(default_factory=list)
    recommended_checks: list[str] = Field(default_factory=list)


class AIAnalysis(BaseModel):
    status: OverallStatus
    summary: str
    problems: list[Problem] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class AnalyzerInfo(BaseModel):
    kind: AnalyzerType
    name: str
    model: str
    is_demo: bool


class ReportError(BaseModel):
    stage: str
    message: str


class Report(BaseModel):
    schema_version: int = 1
    id: str
    created_at: datetime
    period_start: datetime
    period_end: datetime
    source_log: str = "System"
    execution_status: ExecutionStatus = ExecutionStatus.COMPLETED
    error: ReportError | None = None
    analyzer: AnalyzerInfo
    stats: EventStats
    groups: list[EventGroup] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    analysis: AIAnalysis


class ReportSummary(BaseModel):
    id: str
    created_at: datetime
    execution_status: ExecutionStatus = ExecutionStatus.COMPLETED
    status: OverallStatus
    analyzer_name: str
    model: str
    total_events: int
    error_message: str | None = None


class Job(BaseModel):
    id: str
    status: JobStatus = JobStatus.QUEUED
    stage: str = "queued"
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    report_id: str | None = None
    error: str | None = None
