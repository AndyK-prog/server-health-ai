import logging
from datetime import timedelta
from uuid import uuid4

import pytest

from app.reporting import ReportNotFound, ReportStore
from tests.helpers import NOW, make_report


def store(tmp_path):
    return ReportStore(tmp_path / "reports", logging.getLogger("test-reports"))


def test_save_get_and_list_round_trip(tmp_path):
    reports = store(tmp_path)
    report = make_report()
    reports.save(report)
    loaded = reports.get(report.id)
    assert loaded.id == report.id
    assert loaded.stats.total_events == 1
    assert reports.list()[0].id == report.id


def test_invalid_report_id_is_not_a_path(tmp_path):
    reports = store(tmp_path)
    with pytest.raises(ReportNotFound):
        reports.get("../../settings")


def test_retention_deletes_only_expired_application_reports(tmp_path):
    reports = store(tmp_path)
    expired = make_report(NOW - timedelta(days=60))
    current = make_report(NOW - timedelta(days=2))
    reports.save(expired)
    reports.save(current)
    unrelated = reports.directory / "notes.json"
    unrelated.write_text("do not delete", encoding="utf-8")

    removed = reports.purge_expired(30, NOW)

    assert removed == 1
    assert not (reports.directory / f"{expired.id}.json").exists()
    assert (reports.directory / f"{current.id}.json").exists()
    assert unrelated.read_text(encoding="utf-8") == "do not delete"


def test_zero_retention_keeps_reports(tmp_path):
    reports = store(tmp_path)
    report = make_report(NOW - timedelta(days=1000))
    reports.save(report)
    assert reports.purge_expired(0, NOW) == 0
    assert reports.get(report.id).id == report.id


def test_history_does_not_show_same_report_id_twice(tmp_path):
    reports = store(tmp_path)
    report = make_report()
    reports.save(report)
    duplicate = reports.directory / f"{uuid4()}.json"
    duplicate.write_text(report.model_dump_json(), encoding="utf-8")

    history = reports.list()

    assert len(history) == 1
    assert history[0].id == report.id
