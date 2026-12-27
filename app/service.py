from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Callable

from app.analyzers.demo import DemoAnalyzer
from app.analyzers.ollama import OllamaAnalyzer
from app.collector import EventCollector, SyntheticEventCollector
from app.config import ConfigStore, resolve_period
from app.models import (
    AIAnalysis,
    AnalysisRequest,
    AnalyzerInfo,
    AnalyzerType,
    EventStats,
    ExecutionStatus,
    OverallStatus,
    Report,
    ReportError,
    Settings,
)
from app.preprocessor import preprocess
from app.redaction import safe_error
from app.reporting import ReportStore
from app.secrets import CredentialStore


class AnalysisService:
    def __init__(
        self,
        config: ConfigStore,
        reports: ReportStore,
        credentials: CredentialStore,
        collector_factory: Callable[[], EventCollector],
        logger: logging.Logger,
    ):
        self.config = config
        self.reports = reports
        self.credentials = credentials
        self.collector_factory = collector_factory
        self.logger = logger

    def _safe_error(self, exc: Exception) -> str:
        try:
            api_key = self.credentials.get()
        except Exception:
            api_key = None
        return safe_error(exc, [api_key])

    def _log_failure(self, event: str, report_id: str, exc: Exception) -> None:
        self.logger.error(
            "%s report_id=%s error_type=%s error=%s",
            event,
            report_id,
            type(exc).__name__,
            self._safe_error(exc),
        )

    def execute(self, request: AnalysisRequest, report_id: str, progress: Callable[[str], None]) -> Report:
        started = datetime.now(UTC)
        settings = Settings()
        execution_status = ExecutionStatus.COMPLETED
        report_error: ReportError | None = None
        stats = EventStats()
        groups = []
        limitations: list[str] = []
        analysis: AIAnalysis | None = None

        try:
            settings = self.config.load()
        except Exception as exc:
            execution_status = ExecutionStatus.FAILED
            report_error = ReportError(stage="settings", message=self._safe_error(exc))
            limitations.append("Настройки не прочитаны; сбор и анализ не выполнялись.")
            self._log_failure("settings_failed", report_id, exc)

        start, end = resolve_period(request)
        self.logger.info(
            "analysis_started report_id=%s analyzer=%s start=%s end=%s",
            report_id,
            request.analyzer.value,
            start.isoformat(),
            end.isoformat(),
        )

        if request.analyzer == AnalyzerType.DEMO:
            analyzer = DemoAnalyzer()
            info = AnalyzerInfo(kind=request.analyzer, name=analyzer.name, model=analyzer.model, is_demo=True)
        else:
            analyzer = OllamaAnalyzer(settings, self.credentials)
            info = AnalyzerInfo(kind=request.analyzer, name=analyzer.name, model=analyzer.model, is_demo=False)

        prepared = None
        if report_error is None:
            progress("collecting")
            collector: EventCollector = (
                SyntheticEventCollector() if request.analyzer == AnalyzerType.DEMO else self.collector_factory()
            )
            try:
                batch = collector.collect(start, end, settings.levels, settings.max_events)
                prepared = preprocess(batch, settings, start, end)
                stats = prepared.stats
                groups = list(prepared.groups)
                limitations = list(prepared.limitations)
                if request.analyzer == AnalyzerType.DEMO:
                    limitations.append("Использованы синтетические события; Windows Event Log не читался.")
                self.logger.info(
                    "collection_finished report_id=%s count=%s groups=%s limited=%s",
                    report_id,
                    stats.total_events,
                    stats.unique_groups,
                    batch.limit_reached,
                )
            except Exception as exc:
                execution_status = ExecutionStatus.FAILED
                report_error = ReportError(stage="collection", message=self._safe_error(exc))
                limitations.append("Сбор событий не выполнен; нулевая статистика не означает отсутствие событий.")
                self._log_failure("collection_failed", report_id, exc)

        if report_error is None and prepared is not None:
            progress("analyzing")
            analysis_started = datetime.now(UTC)
            self.logger.info(
                "analyzer_request_started report_id=%s analyzer=%s model=%s payload_chars=%s",
                report_id,
                info.name,
                info.model,
                len(prepared.model_dump_json()),
            )
            try:
                analysis = analyzer.analyze(prepared)
                self.logger.info(
                    "analysis_finished report_id=%s analyzer=%s model=%s duration_ms=%s status=%s",
                    report_id,
                    info.name,
                    info.model,
                    round((datetime.now(UTC) - analysis_started).total_seconds() * 1000),
                    analysis.status.value,
                )
            except Exception as exc:
                execution_status = ExecutionStatus.FAILED
                report_error = ReportError(stage="analysis", message=self._safe_error(exc))
                limitations.append("Статистика и группы сохранены; результат анализатора не получен или отклонён.")
                self._log_failure("analysis_failed", report_id, exc)

        if report_error is not None:
            analysis = AIAnalysis(
                status=OverallStatus.INSUFFICIENT_DATA,
                summary=f"Отчёт сформирован с ошибкой на этапе {report_error.stage}: {report_error.message}",
                problems=[],
                uncertainties=["Оценка состояния сервера не выполнена; сначала устраните указанную ошибку."],
            )

        assert analysis is not None
        progress("saving")
        report = Report(
            id=report_id,
            created_at=datetime.now(UTC),
            period_start=start,
            period_end=end,
            execution_status=execution_status,
            error=report_error,
            analyzer=info,
            stats=stats,
            groups=groups,
            limitations=limitations,
            analysis=analysis,
        )
        self.reports.save(report)
        removed = self.reports.purge_expired(settings.report_retention_days)
        self.logger.info(
            "report_saved report_id=%s execution_status=%s duration_ms=%s expired_removed=%s",
            report_id,
            execution_status.value,
            round((datetime.now(UTC) - started).total_seconds() * 1000),
            removed,
        )
        return report
