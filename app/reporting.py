from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from app.models import Report, ReportSummary


_REPORT_NAME = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.json$")


class ReportNotFound(RuntimeError):
    pass


class ReportStore:
    def __init__(self, directory: Path, logger: logging.Logger):
        self.directory = directory
        self.logger = logger
        self.directory.mkdir(parents=True, exist_ok=True)

    def save(self, report: Report) -> Path:
        path = self.directory / f"{report.id}.json"
        temporary = self.directory / f"{report.id}.tmp"
        temporary.write_text(
            report.model_dump_json(indent=2),
            encoding="utf-8",
        )
        temporary.replace(path)
        return path

    def get(self, report_id: str) -> Report:
        path = self._validated_path(report_id)
        if not path.exists():
            raise ReportNotFound("Отчёт не найден")
        try:
            return Report.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError, ValueError) as exc:
            raise ReportNotFound(f"Отчёт повреждён или имеет неверный формат: {exc}") from exc

    def list(self) -> list[ReportSummary]:
        summaries: list[ReportSummary] = []
        seen_ids: set[str] = set()
        for path in self.directory.glob("*.json"):
            if not _REPORT_NAME.fullmatch(path.name):
                continue
            try:
                report = Report.model_validate_json(path.read_text(encoding="utf-8"))
                if path.stem != report.id:
                    self.logger.warning("report_id_mismatch_skipped file=%s", path.name)
                    continue
                if report.id in seen_ids:
                    self.logger.warning("report_duplicate_skipped report_id=%s file=%s", report.id, path.name)
                    continue
                seen_ids.add(report.id)
                summaries.append(
                    ReportSummary(
                        id=report.id,
                        created_at=report.created_at,
                        execution_status=report.execution_status,
                        status=report.analysis.status,
                        analyzer_name=report.analyzer.name,
                        model=report.analyzer.model,
                        total_events=report.stats.total_events,
                        error_message=report.error.message if report.error else None,
                    )
                )
            except (OSError, ValidationError, ValueError) as exc:
                self.logger.warning("report_read_failed file=%s error=%s", path.name, exc)
        return sorted(summaries, key=lambda item: item.created_at, reverse=True)

    def purge_expired(self, retention_days: int, now: datetime | None = None) -> int:
        if retention_days == 0:
            return 0
        current = (now or datetime.now(UTC)).astimezone(UTC)
        cutoff = current - timedelta(days=retention_days)
        removed = 0
        for path in self.directory.glob("*.json"):
            if not _REPORT_NAME.fullmatch(path.name):
                continue
            try:
                report = Report.model_validate_json(path.read_text(encoding="utf-8"))
                if report.created_at.astimezone(UTC) < cutoff:
                    path.unlink()
                    removed += 1
            except (OSError, ValidationError, ValueError) as exc:
                self.logger.warning("report_cleanup_skipped file=%s error=%s", path.name, exc)
        return removed

    def _validated_path(self, report_id: str) -> Path:
        filename = f"{report_id}.json"
        if not _REPORT_NAME.fullmatch(filename):
            raise ReportNotFound("Некорректный идентификатор отчёта")
        return self.directory / filename


def new_report_id() -> str:
    return str(uuid4())
