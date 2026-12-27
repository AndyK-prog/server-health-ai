from __future__ import annotations

from typing import Protocol

from app.models import AIAnalysis, OverallStatus, PreparedEvents


class AnalyzerError(RuntimeError):
    pass


class Analyzer(Protocol):
    name: str
    model: str

    def analyze(self, prepared: PreparedEvents) -> AIAnalysis: ...


def insufficient_data_analysis(reason: str) -> AIAnalysis:
    return AIAnalysis(
        status=OverallStatus.INSUFFICIENT_DATA,
        summary=reason,
        problems=[],
        uncertainties=["Для анализа нет событий выбранных уровней за указанный период."],
    )
