import time
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app import __version__
from app.analyzers.base import AnalyzerError
from app.main import create_app
from app.models import CollectionBatch, Settings
from app.secrets import CredentialStore
from tests.helpers import FakeCredentialBackend, StaticCollector, make_event


def make_client(tmp_path, collector_factory=None):
    backend = FakeCredentialBackend()
    app = create_app(tmp_path / "data", collector_factory=collector_factory, credentials=CredentialStore(backend))
    return TestClient(app), backend


def wait_for_job(client, job_id):
    for _ in range(100):
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200
        job = response.json()
        if job["status"] in {"completed", "failed"}:
            return job
        time.sleep(0.02)
    raise AssertionError("Job did not finish")


def test_health_and_pages(tmp_path):
    with make_client(tmp_path)[0] as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert "Server Health AI" in client.get("/").text
        assert __version__ in client.get("/").text
        assert "Windows Credential Manager" in client.get("/settings").text


def test_demo_end_to_end_without_windows_or_ollama(tmp_path):
    with make_client(tmp_path)[0] as client:
        response = client.post("/api/analysis", json={"period_preset": "day", "analyzer": "demo"})
        assert response.status_code == 202
        job = wait_for_job(client, response.json()["id"])
        assert job["status"] == "completed", job["error"]

        report_response = client.get(f"/api/reports/{job['report_id']}")
        assert report_response.status_code == 200
        report = report_response.json()
        assert report["analyzer"]["is_demo"] is True
        assert report["execution_status"] == "completed"
        assert report["stats"]["total_events"] == 5
        assert report["stats"]["critical_count"] == 1
        assert report["stats"]["error_count"] == 2
        assert client.get("/api/reports").json()[0]["id"] == report["id"]


def test_settings_and_credential_manager_are_separate(tmp_path):
    client, backend = make_client(tmp_path)
    with client:
        settings = Settings().model_dump(mode="json")
        settings["ollama_model"] = "test-model"
        assert client.put("/api/settings", json=settings).status_code == 200
        assert client.get("/api/settings").json()["settings"]["ollama_model"] == "test-model"

        secret = "test-secret-never-write-to-json"
        assert client.put("/api/settings/api-key", json={"api_key": secret}).status_code == 200
        assert client.get("/api/settings").json()["api_key_configured"] is True
        settings_text = (tmp_path / "data" / "settings.json").read_text(encoding="utf-8")
        assert secret not in settings_text
        log_text = (tmp_path / "data" / "logs" / "app.log").read_text(encoding="utf-8")
        assert secret not in log_text
        assert backend.values[("ServerHealthAI", "ollama")] == secret

        assert client.delete("/api/settings/api-key").status_code == 200
        assert client.get("/api/settings").json()["api_key_configured"] is False


def test_analysis_error_returns_saved_report(tmp_path, monkeypatch):
    class FailingAnalyzer:
        name = "OllamaAnalyzer"
        model = "test-model"

        def __init__(self, settings, credentials):
            pass

        def analyze(self, prepared):
            raise AnalyzerError("Тестовая ошибка анализа")

    monkeypatch.setattr("app.service.OllamaAnalyzer", FailingAnalyzer)
    collector = StaticCollector(CollectionBatch(events=[make_event(timestamp=datetime.now(UTC))]))
    client, _ = make_client(tmp_path, lambda: collector)
    with client:
        response = client.post("/api/analysis", json={"period_preset": "day", "analyzer": "ollama"})
        job = wait_for_job(client, response.json()["id"])
        assert job["status"] == "completed", job["error"]
        report = client.get(f"/api/reports/{job['report_id']}").json()
        assert report["execution_status"] == "failed"
        assert report["error"]["stage"] == "analysis"
        assert report["stats"]["total_events"] == 1
        history = client.get("/api/reports").json()
        assert history[0]["execution_status"] == "failed"
        assert history[0]["error_message"] == "Тестовая ошибка анализа"


def test_invalid_analysis_period_does_not_start_job(tmp_path):
    with make_client(tmp_path)[0] as client:
        response = client.post("/api/analysis", json={"period_preset": "custom", "analyzer": "demo"})
        assert response.status_code == 422


def test_inverted_analysis_period_does_not_start_job(tmp_path):
    with make_client(tmp_path)[0] as client:
        response = client.post(
            "/api/analysis",
            json={
                "period_preset": "custom",
                "custom_start": "2026-12-26T12:00:00Z",
                "custom_end": "2026-12-26T11:00:00Z",
                "analyzer": "demo",
            },
        )
        assert response.status_code == 422
        assert client.get("/api/reports").json() == []


def test_missing_report_returns_404(tmp_path):
    with make_client(tmp_path)[0] as client:
        assert client.get("/api/reports/00000000-0000-0000-0000-000000000000").status_code == 404
