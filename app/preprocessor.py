from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime

from app.models import (
    CollectionBatch,
    EventGroup,
    EventRecord,
    EventStats,
    PreparedEvents,
    ProviderCount,
    Settings,
)


_GUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}\b")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_LONG_HEX_RE = re.compile(r"\b0x[0-9a-fA-F]+\b")
_NUMBER_RE = re.compile(r"\b\d+\b")
_SPACE_RE = re.compile(r"\s+")


def normalize_message(message: str) -> str:
    value = _SPACE_RE.sub(" ", message).strip()
    value = _GUID_RE.sub("{guid}", value)
    value = _IPV4_RE.sub("{ip}", value)
    value = _LONG_HEX_RE.sub("{hex}", value)
    return _NUMBER_RE.sub("{n}", value)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.astimezone()
    return value.astimezone(UTC)


def preprocess(batch: CollectionBatch, settings: Settings, start: datetime, end: datetime) -> PreparedEvents:
    period_start = _as_utc(start)
    period_end = _as_utc(end)
    if period_start >= period_end:
        raise ValueError("Начало периода должно быть раньше окончания")

    normalized_events: list[EventRecord] = []
    outside_period = 0
    excluded_levels = 0
    selected_levels = set(settings.levels)
    for event in batch.events:
        normalized = event.model_copy(update={"timestamp": _as_utc(event.timestamp)})
        if normalized.timestamp < period_start or normalized.timestamp > period_end:
            outside_period += 1
            continue
        if normalized.level not in selected_levels:
            excluded_levels += 1
            continue
        normalized_events.append(normalized)

    events = sorted(normalized_events, key=lambda event: event.timestamp)
    level_counts = Counter(event.level for event in events)
    provider_counts = Counter(event.provider for event in events)
    limitations: list[str] = []

    if outside_period:
        limitations.append(f"Исключено событий вне выбранного периода: {outside_period}.")
    if excluded_levels:
        limitations.append(f"Исключено событий с уровнями вне выбранного фильтра: {excluded_levels}.")
    if batch.limit_reached:
        limitations.append(
            f"Достигнут лимит {settings.max_events} событий; обработаны самые новые события выбранного периода."
        )
    if not events:
        limitations.append("За выбранный период события Critical, Error и Warning не найдены.")

    grouped: dict[tuple[str, int, int, str], list[EventRecord]] = {}
    truncated_messages = 0
    for event in events:
        template = normalize_message(event.message) or "Текст сообщения отсутствует"
        if len(template) > settings.max_message_chars:
            template = template[: settings.max_message_chars].rstrip() + "…"
            truncated_messages += 1
        key = (event.provider, event.event_id, event.level, template)
        grouped.setdefault(key, []).append(event)

    if truncated_messages:
        limitations.append(f"Сокращены тексты сообщений в {truncated_messages} вхождениях групп.")

    groups: list[EventGroup] = []
    for (provider, event_id, level, template), occurrences in grouped.items():
        groups.append(
            EventGroup(
                provider=provider,
                event_id=event_id,
                level=level,
                level_name=occurrences[0].level_name,
                message_template=template,
                count=len(occurrences),
                first_seen=occurrences[0].timestamp.replace(microsecond=(occurrences[0].timestamp.microsecond // 1000) * 1000),
                last_seen=occurrences[-1].timestamp.replace(microsecond=(occurrences[-1].timestamp.microsecond // 1000) * 1000),
            )
        )
    groups.sort(key=lambda group: (-group.count, -group.last_seen.timestamp(), group.provider, group.event_id))

    stats = EventStats(
        total_events=len(events),
        critical_count=level_counts[1],
        error_count=level_counts[2],
        warning_count=level_counts[3],
        unique_groups=len(groups),
        top_providers=[
            ProviderCount(provider=provider, count=count)
            for provider, count in sorted(provider_counts.items(), key=lambda item: (-item[1], item[0]))[:10]
        ],
    )

    selected: list[EventGroup] = []
    used_chars = 1000
    for group in groups:
        group_size = len(group.message_template) + len(group.provider) + 250
        if len(selected) >= settings.max_groups or used_chars + group_size > settings.max_analysis_chars:
            break
        selected.append(group)
        used_chars += group_size

    omitted = len(groups) - len(selected)
    if omitted:
        limitations.append(
            f"В анализ включено {len(selected)} из {len(groups)} групп; не включены {omitted} менее частые или объёмные группы."
        )
    if groups and not selected:
        limitations.append(
            "Ни одна группа не поместилась в ограничение данных анализа; увеличьте лимит символов или уменьшите длину сообщений."
        )

    return PreparedEvents(
        period_start=period_start,
        period_end=period_end,
        stats=stats,
        groups=selected,
        limitations=limitations,
    )
