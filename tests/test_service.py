import logging
from datetime import UTC, datetime
from uuid import uuid4

from app.analyzers.base import AnalyzerError
from app.collector import CollectionError
from app.config import ConfigStore
from app.models import AnalysisRequest, AnalyzerType, CollectionBatch, ExecutionStatus, OverallStatus
from app.reporting import ReportStore
from app.secrets import CredentialStore
from app.service import AnalysisService
from tests.helpers import FakeCredentialBackend, StaticCollector, make_event


def test_empty_system_saves_insufficient_data_without_ollama(tmp_path):
    config = ConfigStore(tmp_path / "settings.json")
    reports = ReportStore(tmp_path / "reports", logging.getLogger("test-service"))
    service = AnalysisService(
        config,
        reports,
        CredentialStore(FakeCredentialBackend()),
        lambda: StaticCollector(CollectionBatch()),
        logging.getLogger("test-service"),
    )
    stages = []
    report_id = str(uuid4())

    report = service.execute(
        AnalysisRequest(analyzer=AnalyzerType.OLLAMA),
        report_id,
        stages.append,
    )

    assert report.analysis.status == OverallStatus.INSUFFICIENT_DATA
    assert report.stats.total_events == 0
    assert reports.get(report_id).id == report_id
    assert stages == ["collecting", "analyzing", "saving"]


def make_service(tmp_path, collector):
    config = ConfigStore(tmp_path / "settings.json")
    reports = ReportStore(tmp_path / "reports", logging.getLogger("test-service"))
    return AnalysisService(
        config,
        reports,
        CredentialStore(FakeCredentialBackend()),
        lambda: collector,
        logging.getLogger("test-service"),
    ), reports


def test_analysis_error_is_saved_with_collected_statistics(tmp_path, monkeypatch):
    class FailingAnalyzer:
        name = "OllamaAnalyzer"
        model = "test-model"

        def __init__(self, settings, credentials):
            pass

        def analyze(self, prepared):
            raise AnalyzerError("Тестовый неверный ответ")

    monkeypatch.setattr("app.service.OllamaAnalyzer", FailingAnalyzer)
    collector = StaticCollector(CollectionBatch(events=[make_event(timestamp=datetime.now(UTC))]))
    service, reports = make_service(tmp_path, collector)
    report_id = str(uuid4())

    report = service.execute(AnalysisRequest(analyzer=AnalyzerType.OLLAMA), report_id, lambda stage: None)

    assert report.execution_status == ExecutionStatus.FAILED
    assert report.error.stage == "analysis"
    assert report.stats.total_events == 1
    assert len(report.groups) == 1
    assert reports.get(report_id).error.message == "Тестовый неверный ответ"


def test_collection_error_is_saved_without_false_empty_statistics(tmp_path):
    class FailingCollector:
        def collect(self, start, end, levels, max_events):
            raise CollectionError("Тестовый отказ доступа")

    service, reports = make_service(tmp_path, FailingCollector())
    report_id = str(uuid4())

    report = service.execute(AnalysisRequest(analyzer=AnalyzerType.OLLAMA), report_id, lambda stage: None)

    assert report.execution_status == ExecutionStatus.FAILED
    assert report.error.stage == "collection"
    assert report.stats.total_events == 0
    assert any("не означает отсутствие событий" in item for item in report.limitations)
    assert reports.get(report_id).id == report_id


def test_each_run_creates_independent_report(tmp_path):
    service, reports = make_service(tmp_path, StaticCollector(CollectionBatch()))
    request = AnalysisRequest(analyzer=AnalyzerType.DEMO)

    first = service.execute(request, str(uuid4()), lambda stage: None)
    second = service.execute(request, str(uuid4()), lambda stage: None)

    assert first.id != second.id
    assert first.created_at.tzinfo is not None
    assert second.created_at.tzinfo is not None
    assert first.stats is not second.stats
    assert first.groups is not second.groups
    assert len(reports.list()) == 2


def test_api_key_is_redacted_from_failed_report_and_log(tmp_path, monkeypatch, caplog):
    secret = "test-secret-from-analysis-failure"

    class SecretLeakingAnalyzer:
        name = "OllamaAnalyzer"
        model = "test-model"

        def __init__(self, settings, credentials):
            pass

        def analyze(self, prepared):
            raise AnalyzerError(f"Authorization: Bearer {secret}")

    monkeypatch.setattr("app.service.OllamaAnalyzer", SecretLeakingAnalyzer)
    backend = FakeCredentialBackend()
    backend.values[("ServerHealthAI", "ollama")] = secret
    logger = logging.getLogger("test-service-secret-redaction")
    service = AnalysisService(
        ConfigStore(tmp_path / "settings.json"),
        ReportStore(tmp_path / "reports", logger),
        CredentialStore(backend),
        lambda: StaticCollector(CollectionBatch(events=[make_event(timestamp=datetime.now(UTC))])),
        logger,
    )

    with caplog.at_level(logging.ERROR, logger=logger.name):
        report = service.execute(AnalysisRequest(), str(uuid4()), lambda stage: None)

    assert report.execution_status == ExecutionStatus.FAILED
    assert secret not in report.error.message
    assert secret not in caplog.text
    assert "[скрыто]" in report.error.message
