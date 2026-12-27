import logging
import sys
from datetime import UTC, timedelta
from types import SimpleNamespace

import pytest

from app.collector import CollectionError, SyntheticEventCollector, WindowsEventCollector
from tests.helpers import NOW


EVENT_XML = """<Event xmlns="http://schemas.microsoft.com/win/2004/08/events/event">
<System>
  <Provider Name="TestProvider"/>
  <EventID>7031</EventID>
  <Level>2</Level>
  <TimeCreated SystemTime="2026-12-26T10:11:12.1234567Z"/>
  <EventRecordID>12345</EventRecordID>
  <Channel>System</Channel>
</System>
<EventData><Data>ServiceOne</Data><Data>Second value</Data></EventData>
</Event>"""


def test_parse_event_xml():
    event = WindowsEventCollector._parse_event(EVENT_XML)
    assert event.provider == "TestProvider"
    assert event.event_id == 7031
    assert event.level_name == "Error"
    assert event.record_id == 12345
    assert event.timestamp.tzinfo == UTC


def test_fallback_uses_event_data_not_xml_markup():
    message = WindowsEventCollector._fallback_message(EVENT_XML)
    assert "ServiceOne" in message
    assert "Second value" in message
    assert "<Event" not in message


def test_xpath_time_is_utc():
    event = WindowsEventCollector._parse_event(EVENT_XML)
    assert WindowsEventCollector._xpath_time(event.timestamp) == "2026-12-26T10:11:12.123Z"


def test_synthetic_collector_honours_levels_and_limit():
    collector = SyntheticEventCollector()
    batch = collector.collect(NOW - timedelta(days=1), NOW, [1, 2], 2)
    assert len(batch.events) == 2
    assert batch.limit_reached is True
    assert {event.level for event in batch.events} <= {1, 2}
    assert [event.record_id for event in batch.events] == [2, 3]


def test_windows_access_denied_has_clear_message(monkeypatch):
    class AccessDenied(Exception):
        winerror = 5

    fake = SimpleNamespace(
        EvtQueryChannelPath=1,
        EvtQueryReverseDirection=2,
        EvtQuery=lambda channel, flags, query: (_ for _ in ()).throw(AccessDenied("denied")),
    )
    monkeypatch.setitem(sys.modules, "win32evtlog", fake)
    collector = WindowsEventCollector(logging.getLogger("test-collector"))

    with pytest.raises(CollectionError, match="Недостаточно прав"):
        collector.collect(NOW - timedelta(days=1), NOW, [1, 2, 3], 10)


def test_windows_limit_and_handles(monkeypatch):
    class Handle:
        def __init__(self):
            self.closed = False

        def Close(self):
            self.closed = True

    query_handle = Handle()
    event_handles = []
    queries = []

    def evt_query(channel, flags, query):
        queries.append((channel, query))
        return query_handle

    def evt_next(query, count, timeout, flags):
        if event_handles:
            return []
        handles = [Handle() for _ in range(count)]
        event_handles.extend(handles)
        return handles

    fake = SimpleNamespace(
        EvtQueryChannelPath=1,
        EvtQueryReverseDirection=2,
        EvtRenderEventXml=0,
        EvtFormatMessageEvent=1,
        EvtQuery=evt_query,
        EvtNext=evt_next,
        EvtRender=lambda handle, mode: EVENT_XML,
        EvtOpenPublisherMetadata=lambda provider: (_ for _ in ()).throw(RuntimeError("no metadata")),
    )
    monkeypatch.setitem(sys.modules, "win32evtlog", fake)
    collector = WindowsEventCollector(logging.getLogger("test-collector"))

    batch = collector.collect(NOW - timedelta(days=1), NOW, [1, 3], 2)

    assert len(batch.events) == 2
    assert batch.limit_reached is True
    assert queries[0][0] == "System"
    assert "Level=1 or Level=3" in queries[0][1]
    assert query_handle.closed
    assert len(event_handles) == 3
    assert all(handle.closed for handle in event_handles)
