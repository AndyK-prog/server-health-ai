from __future__ import annotations

from app.analyzers.base import insufficient_data_analysis
from app.models import AIAnalysis, Evidence, OverallStatus, PreparedEvents, Problem


def format_event_count(count: int) -> str:
    if 10 <= count % 100 <= 20:
        word = "событий"
    elif count % 10 == 1:
        word = "событие"
    elif 2 <= count % 10 <= 4:
        word = "события"
    else:
        word = "событий"
    return f"{count} {word}"


class DemoAnalyzer:
    name = "DemoAnalyzer"
    model = "deterministic-rules"

    def analyze(self, prepared: PreparedEvents) -> AIAnalysis:
        stats = prepared.stats
        if stats.total_events == 0:
            return insufficient_data_analysis("Демонстрационный анализ: события не найдены.")
        if not prepared.groups:
            return insufficient_data_analysis(
                "Демонстрационный анализ: ни одна группа не поместилась в ограничение данных анализа."
            )

        problems: list[Problem] = []
        selected_groups = [group for group in prepared.groups if group.level in {1, 2}]
        if not selected_groups:
            selected_groups = prepared.groups[:1]

        for group in selected_groups[:3]:
            severity = "critical" if group.level == 1 else "error" if group.level == 2 else "warning"
            problems.append(
                Problem(
                    title=f"{group.provider}: событие {group.event_id}",
                    severity=severity,
                    description=f"Демонстрационная группа содержит {format_event_count(group.count)}: {group.message_template}",
                    evidence=[
                        Evidence(
                            provider=group.provider,
                            event_id=group.event_id,
                            count=group.count,
                            first_seen=group.first_seen,
                            last_seen=group.last_seen,
                        )
                    ],
                    possible_causes=["Демонстрационный анализатор не устанавливает причины событий."],
                    recommended_checks=["Проверьте исходное событие и документацию его поставщика."],
                )
            )

        status = OverallStatus.CRITICAL if stats.critical_count else OverallStatus.ATTENTION
        return AIAnalysis(
            status=status,
            summary=(
                f"Демонстрационный анализ: обработано {format_event_count(stats.total_events)}, "
                f"сформировано {stats.unique_groups} групп. Ollama не использовалась."
            ),
            problems=problems,
            uncertainties=["Это детерминированная демонстрация, а не анализ ИИ."],
        )
