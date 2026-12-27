from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from typing import Protocol

from app.models import CollectionBatch, EventRecord


LEVEL_NAMES = {1: "Critical", 2: "Error", 3: "Warning"}


class CollectionError(RuntimeError):
    pass


class EventCollector(Protocol):
    def collect(self, start: datetime, end: datetime, levels: list[int], max_events: int) -> CollectionBatch: ...


def _close_handle(handle: object) -> None:
    close = getattr(handle, "Close", None)
    if callable(close):
        close()


class WindowsEventCollector:
    def __init__(self, logger: logging.Logger):
        self.logger = logger

    def collect(self, start: datetime, end: datetime, levels: list[int], max_events: int) -> CollectionBatch:
        try:
            import win32evtlog
        except ImportError as exc:
            raise CollectionError("Для чтения Windows Event Log требуется pywin32") from exc

        start_text = self._xpath_time(start)
        end_text = self._xpath_time(end)
        level_expression = " or ".join(f"Level={level}" for level in levels)
        query_text = (
            "*[System[(" + level_expression + ") and "
            f"TimeCreated[@SystemTime >= '{start_text}' and @SystemTime <= '{end_text}']]]"
        )
        flags = win32evtlog.EvtQueryChannelPath | win32evtlog.EvtQueryReverseDirection
        query = None
        events: list[EventRecord] = []
        limit_reached = False
        metadata: dict[str, object] = {}

        try:
            query = win32evtlog.EvtQuery("System", flags, query_text)
            while len(events) <= max_events:
                batch_size = min(100, max_events + 1 - len(events))
                if batch_size <= 0:
                    break
                handles = win32evtlog.EvtNext(query, batch_size, 1000, 0)
                if not handles:
                    break
                for handle in handles:
                    try:
                        xml_text = win32evtlog.EvtRender(handle, win32evtlog.EvtRenderEventXml)
                        event = self._parse_event(xml_text)
                        event.message = self._event_message(win32evtlog, handle, event, xml_text, metadata)
                        events.append(event)
                    finally:
                        _close_handle(handle)
            if len(events) > max_events:
                events = events[:max_events]
                limit_reached = True
            events.sort(key=lambda item: item.timestamp)
            return CollectionBatch(events=events, limit_reached=limit_reached)
        except CollectionError:
            raise
        except Exception as exc:
            if getattr(exc, "winerror", None) == 5:
                raise CollectionError(
                    "Недостаточно прав для чтения журнала System. "
                    "Проверьте права текущей учётной записи Windows."
                ) from exc
            raise CollectionError(f"Не удалось прочитать журнал System: {exc}") from exc
        finally:
            for handle in metadata.values():
                _close_handle(handle)
            if query is not None:
                _close_handle(query)

    @staticmethod
    def _xpath_time(value: datetime) -> str:
        utc_value = value.astimezone(UTC)
        return utc_value.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    @staticmethod
    def _parse_event(xml_text: str) -> EventRecord:
        try:
            root = ET.fromstring(xml_text)
            system = root.find("{*}System")
            if system is None:
                raise ValueError("В событии отсутствует System")
            provider_node = system.find("{*}Provider")
            event_id_node = system.find("{*}EventID")
            level_node = system.find("{*}Level")
            time_node = system.find("{*}TimeCreated")
            record_node = system.find("{*}EventRecordID")
            channel_node = system.find("{*}Channel")

            level = int(level_node.text if level_node is not None and level_node.text else "0")
            timestamp_text = time_node.attrib["SystemTime"] if time_node is not None else ""
            timestamp = datetime.fromisoformat(timestamp_text.replace("Z", "+00:00"))
            return EventRecord(
                timestamp=timestamp,
                level=level,
                level_name=LEVEL_NAMES.get(level, str(level)),
                provider=provider_node.attrib.get("Name", "Unknown") if provider_node is not None else "Unknown",
                event_id=int(event_id_node.text if event_id_node is not None and event_id_node.text else "0"),
                record_id=int(record_node.text) if record_node is not None and record_node.text else None,
                log_name=channel_node.text if channel_node is not None and channel_node.text else "System",
            )
        except (ET.ParseError, KeyError, TypeError, ValueError) as exc:
            raise CollectionError(f"Не удалось разобрать XML события: {exc}") from exc

    def _event_message(
        self,
        win32evtlog: object,
        handle: object,
        event: EventRecord,
        xml_text: str,
        metadata: dict[str, object],
    ) -> str:
        try:
            publisher = metadata.get(event.provider)
            if publisher is None:
                publisher = win32evtlog.EvtOpenPublisherMetadata(event.provider)
                metadata[event.provider] = publisher
            return win32evtlog.EvtFormatMessage(publisher, handle, win32evtlog.EvtFormatMessageEvent).strip()
        except Exception as exc:
            self.logger.debug(
                "message_render_failed provider=%r event_id=%s error=%s",
                event.provider,
                event.event_id,
                exc,
            )
            return self._fallback_message(xml_text)

    @staticmethod
    def _fallback_message(xml_text: str) -> str:
        try:
            root = ET.fromstring(xml_text)
            values = [node.text.strip() for node in root.findall(".//{*}Data") if node.text and node.text.strip()]
            return "Текст сообщения недоступен. Данные события: " + " | ".join(values) if values else ""
        except ET.ParseError:
            return ""


class SyntheticEventCollector:
    """Демонстрационные события; не обращается к Windows Event Log."""

    def collect(self, start: datetime, end: datetime, levels: list[int], max_events: int) -> CollectionBatch:
        definitions = [
            (1, "Synthetic/Disk", 1001, "Синтетическая ошибка диска на устройстве Disk 0"),
            (2, "Synthetic/Service", 2001, "Синтетическая служба ServerHealthDemo неожиданно остановлена"),
            (2, "Synthetic/Service", 2001, "Синтетическая служба ServerHealthDemo неожиданно остановлена"),
            (3, "Synthetic/Update", 3001, "Синтетическое предупреждение об отложенном обновлении"),
            (3, "Synthetic/Network", 3002, "Синтетическая потеря сетевого подключения на интерфейсе Demo0"),
        ]
        span = end - start
        events = []
        for index, (level, provider, event_id, message) in enumerate(definitions, start=1):
            if level not in levels:
                continue
            timestamp = start + span * (index / (len(definitions) + 1))
            events.append(
                EventRecord(
                    timestamp=timestamp,
                    level=level,
                    level_name=LEVEL_NAMES[level],
                    provider=provider,
                    event_id=event_id,
                    record_id=index,
                    message=message,
                )
            )
        limited = events[-max_events:]
        return CollectionBatch(events=limited, limit_reached=len(events) > len(limited))
