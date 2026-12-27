from datetime import timedelta

import pytest

from app.models import CollectionBatch, Settings
from app.preprocessor import normalize_message, preprocess
from tests.helpers import NOW, make_event, make_prepared


def test_statistics_and_grouping_are_based_on_events():
    events = [
        make_event(index=1, level=1, provider="Disk", event_id=7, message="Disk 10 error at 192.168.1.10"),
        make_event(index=2, level=1, provider="Disk", event_id=7, message="Disk 20 error at 192.168.1.20"),
        make_event(index=3, level=3, provider="Network", event_id=8),
    ]
    prepared = make_prepared(events)
    assert prepared.stats.total_events == 3
    assert prepared.stats.critical_count == 2
    assert prepared.stats.warning_count == 1
    assert prepared.stats.unique_groups == 2
    group = next(item for item in prepared.groups if item.provider == "Disk")
    assert group.count == 2
    assert group.message_template == "Disk {n} error at {ip}"


def test_top_providers_are_sorted_by_count():
    events = [make_event(index=1, provider="B"), make_event(index=2, provider="A"), make_event(index=3, provider="A")]
    prepared = make_prepared(events)
    assert [(item.provider, item.count) for item in prepared.stats.top_providers] == [("A", 2), ("B", 1)]


def test_collection_limit_is_explicit():
    prepared = make_prepared(settings=Settings(max_events=1), limited=True)
    assert any("Достигнут лимит 1" in item for item in prepared.limitations)


def test_group_and_payload_limits_are_explicit():
    events = [make_event(index=index, event_id=index, message="X" * 500) for index in range(1, 5)]
    prepared = make_prepared(events, Settings(max_groups=2, max_analysis_chars=1000))
    assert len(prepared.groups) < 4
    assert any("В анализ включено" in item for item in prepared.limitations)


def test_empty_result_has_limitation():
    prepared = make_prepared([])
    assert prepared.stats.total_events == 0
    assert prepared.groups == []
    assert any("не найдены" in item for item in prepared.limitations)


def test_normalize_message_removes_variable_values():
    assert normalize_message("Code 0x000000FF\nvalue 42") == "Code {hex} value {n}"


def test_preprocessor_rechecks_period_and_levels():
    events = [
        make_event(index=1, timestamp=NOW - timedelta(hours=1)),
        make_event(index=2, timestamp=NOW - timedelta(days=1, seconds=1)),
        make_event(index=3, timestamp=NOW + timedelta(seconds=1)),
        make_event(index=4, level=3, timestamp=NOW - timedelta(hours=2)),
    ]

    prepared = preprocess(
        CollectionBatch(events=events),
        Settings(levels=[1, 2]),
        NOW - timedelta(days=1),
        NOW,
    )

    assert prepared.stats.total_events == 1
    assert prepared.groups[0].count == 1
    assert any("вне выбранного периода: 2" in item for item in prepared.limitations)
    assert any("вне выбранного фильтра: 1" in item for item in prepared.limitations)


def test_preprocessor_rejects_inverted_period():
    with pytest.raises(ValueError, match="раньше окончания"):
        preprocess(CollectionBatch(), Settings(), NOW, NOW - timedelta(seconds=1))


def test_too_small_payload_limit_is_explicit():
    prepared = make_prepared(settings=Settings(max_analysis_chars=1000))
    assert prepared.groups == []
    assert any("Ни одна группа не поместилась" in item for item in prepared.limitations)
