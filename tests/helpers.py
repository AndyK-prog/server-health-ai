from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.analyzers.demo import DemoAnalyzer
from app.models import (
    AnalyzerInfo,
    AnalyzerType,
    CollectionBatch,
    EventRecord,
    Report,
    Settings,
)
from app.preprocessor import preprocess


NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


def make_event(
    index: int = 1,
    level: int = 2,
    provider: str = "TestProvider",
    event_id: int = 100,
    message: str = "Test event",
    timestamp: datetime = NOW,
) -> EventRecord:
    return EventRecord(
        timestamp=timestamp,
        level=level,
        level_name={1: "Critical", 2: "Error", 3: "Warning"}[level],
        provider=provider,
        event_id=event_id,
        record_id=index,
        message=message,
    )


def make_prepared(events: list[EventRecord] | None = None, settings: Settings | None = None, limited: bool = False):
    actual_events = events if events is not None else [make_event()]
    return preprocess(
        CollectionBatch(events=actual_events, limit_reached=limited),
        settings or Settings(),
        NOW - timedelta(days=1),
        NOW,
    )


def make_report(created_at: datetime = NOW) -> Report:
    prepared = make_prepared()
    analysis = DemoAnalyzer().analyze(prepared)
    return Report(
        id=str(uuid4()),
        created_at=created_at,
        period_start=prepared.period_start,
        period_end=prepared.period_end,
        analyzer=AnalyzerInfo(kind=AnalyzerType.DEMO, name="DemoAnalyzer", model="rules", is_demo=True),
        stats=prepared.stats,
        groups=prepared.groups,
        limitations=prepared.limitations,
        analysis=analysis,
    )


class StaticCollector:
    def __init__(self, batch: CollectionBatch):
        self.batch = batch

    def collect(self, start, end, levels, max_events):
        return self.batch


class FakeCredentialBackend:
    def __init__(self):
        self.values = {}

    def set_password(self, service, username, value):
        self.values[(service, username)] = value

    def get_password(self, service, username):
        return self.values.get((service, username))

    def delete_password(self, service, username):
        if (service, username) not in self.values:
            from keyring.errors import PasswordDeleteError

            raise PasswordDeleteError("missing")
        del self.values[(service, username)]
