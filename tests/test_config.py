from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.config import ConfigStore, resolve_period
from app.models import AnalysisRequest, PeriodPreset, Settings
from tests.helpers import NOW


def test_default_period_is_last_24_hours():
    start, end = resolve_period(AnalysisRequest(), NOW)
    assert end == NOW
    assert start == NOW - timedelta(days=1)


def test_week_period():
    start, _ = resolve_period(AnalysisRequest(period_preset=PeriodPreset.WEEK), NOW)
    assert start == NOW - timedelta(days=7)


def test_custom_naive_period_is_converted_to_utc():
    request = AnalysisRequest(
        period_preset=PeriodPreset.CUSTOM,
        custom_start=datetime(2026, 12, 25, 10, 0),
        custom_end=datetime(2026, 12, 25, 11, 0),
    )
    start, end = resolve_period(request)
    assert start.tzinfo == UTC
    assert end.tzinfo == UTC
    assert start < end


def test_custom_period_requires_dates():
    with pytest.raises(ValidationError):
        AnalysisRequest(period_preset=PeriodPreset.CUSTOM)


def test_custom_period_can_mix_naive_and_aware_datetimes():
    request = AnalysisRequest(
        period_preset=PeriodPreset.CUSTOM,
        custom_start=datetime(2026, 12, 25, 10, 0),
        custom_end=datetime(2026, 12, 25, 13, 0, tzinfo=UTC),
    )
    start, end = resolve_period(request)
    assert start.tzinfo == UTC
    assert end.tzinfo == UTC


def test_settings_round_trip_and_key_absence(tmp_path):
    store = ConfigStore(tmp_path / "settings.json")
    settings = Settings(ollama_model="qwen3.5:9b", report_retention_days=45)
    store.save(settings)
    loaded = store.load()
    assert loaded.ollama_model == "qwen3.5:9b"
    assert loaded.report_retention_days == 45
    assert "api_key" not in store.path.read_text(encoding="utf-8")


def test_invalid_host_is_rejected():
    with pytest.raises(ValidationError):
        Settings(ollama_host="file:///tmp/socket")
