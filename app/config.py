from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.models import AnalysisRequest, PeriodPreset, PeriodSelection, Settings


class SettingsError(RuntimeError):
    pass


class ConfigStore:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> Settings:
        if not self.path.exists():
            return Settings()
        try:
            return Settings.model_validate(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            raise SettingsError(f"Не удалось прочитать настройки: {exc}") from exc

    def save(self, settings: Settings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(settings.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(self.path)


def resolve_period(selection: PeriodSelection | AnalysisRequest, now: datetime | None = None) -> tuple[datetime, datetime]:
    current = now or datetime.now().astimezone()
    if current.tzinfo is None:
        current = current.astimezone()

    if selection.period_preset == PeriodPreset.CUSTOM:
        assert selection.custom_start is not None and selection.custom_end is not None
        start = selection.custom_start
        end = selection.custom_end
        if start.tzinfo is None:
            start = start.astimezone()
        if end.tzinfo is None:
            end = end.astimezone()
    else:
        delta = timedelta(days=1) if selection.period_preset == PeriodPreset.DAY else timedelta(days=7)
        end = current
        start = current - delta

    start_utc = start.astimezone(UTC)
    end_utc = end.astimezone(UTC)
    if start_utc >= end_utc:
        raise ValueError("Начало периода должно быть раньше окончания")
    return start_utc, end_utc
