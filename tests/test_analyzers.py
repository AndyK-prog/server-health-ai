from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from ollama import ResponseError

from app.analyzers.base import AnalyzerError
from app.analyzers.demo import DemoAnalyzer, format_event_count
from app.analyzers.ollama import OllamaAnalyzer
from app.models import ModelAnalysis, OverallStatus, Settings
from app.secrets import CredentialStore
from tests.helpers import NOW, FakeCredentialBackend, make_event, make_prepared


class FakeClient:
    def __init__(self, content="", model_names=None, error=None):
        self.content = content
        self.model_names = model_names or []
        self.error = error
        self.chat_kwargs = None

    def chat(self, **kwargs):
        self.chat_kwargs = kwargs
        if self.error is not None:
            raise self.error
        return SimpleNamespace(message=SimpleNamespace(content=self.content))

    def list(self):
        if self.error is not None:
            raise self.error
        return SimpleNamespace(models=[SimpleNamespace(model=name) for name in self.model_names])


def credentials():
    return CredentialStore(FakeCredentialBackend())


def test_demo_is_explicitly_not_ai():
    result = DemoAnalyzer().analyze(make_prepared())
    assert result.status == OverallStatus.ATTENTION
    assert "Демонстрационный" in result.summary
    assert any("не анализ ИИ" in item for item in result.uncertainties)


def test_empty_analysis_returns_insufficient_data():
    result = DemoAnalyzer().analyze(make_prepared([]))
    assert result.status == OverallStatus.INSUFFICIENT_DATA
    assert result.problems == []


@pytest.mark.parametrize(
    ("count", "expected"),
    [(1, "1 событие"), (2, "2 события"), (5, "5 событий"), (11, "11 событий"), (21, "21 событие")],
)
def test_russian_event_count(count, expected):
    assert format_event_count(count) == expected


def test_ollama_uses_schema_and_unloads_model():
    analysis = DemoAnalyzer().analyze(make_prepared())
    client = FakeClient(analysis.model_dump_json())
    analyzer = OllamaAnalyzer(Settings(), credentials(), client=client)
    result = analyzer.analyze(make_prepared())
    assert result.status == analysis.status
    assert client.chat_kwargs["keep_alive"] == 0
    assert client.chat_kwargs["format"] == ModelAnalysis.model_json_schema()
    assert client.chat_kwargs["stream"] is False


def test_invalid_model_json_is_not_returned_as_report():
    analyzer = OllamaAnalyzer(Settings(), credentials(), client=FakeClient("not json"))
    with pytest.raises(AnalyzerError, match="схеме|Ошибка анализа"):
        analyzer.analyze(make_prepared())


def test_unknown_model_evidence_is_rejected_precisely():
    prepared = make_prepared()
    analysis = DemoAnalyzer().analyze(prepared)
    analysis.problems[0].evidence[0].event_id = 999999
    client = FakeClient(analysis.model_dump_json())
    analyzer = OllamaAnalyzer(Settings(), credentials(), client=client)
    with pytest.raises(AnalyzerError, match="event_id=999999"):
        analyzer.analyze(prepared)


def test_model_count_and_time_fields_are_ignored():
    prepared = make_prepared()
    analysis = DemoAnalyzer().analyze(prepared)
    model_evidence = analysis.problems[0].evidence[0]
    model_evidence.count = 999
    model_evidence.first_seen = NOW + timedelta(days=30)
    model_evidence.last_seen = NOW + timedelta(days=31)
    analyzer = OllamaAnalyzer(Settings(), credentials(), client=FakeClient(analysis.model_dump_json()))

    result = analyzer.analyze(prepared)

    actual = result.problems[0].evidence[0]
    assert actual.count == 1
    assert actual.first_seen == prepared.groups[0].first_seen
    assert actual.last_seen == prepared.groups[0].last_seen


def test_model_evidence_schema_has_only_provider_and_event_id():
    properties = ModelAnalysis.model_json_schema()["$defs"]["EvidenceReference"]["properties"]
    assert set(properties) == {"provider", "event_id"}


def test_model_can_aggregate_same_provider_and_event_id():
    events = [
        make_event(index=1, message="First template", timestamp=NOW),
        make_event(index=2, message="Second template", timestamp=NOW - timedelta(minutes=1)),
    ]
    prepared = make_prepared(events)
    assert len(prepared.groups) == 2
    analysis = DemoAnalyzer().analyze(prepared)
    analysis.problems = analysis.problems[:1]
    evidence = analysis.problems[0].evidence[0]
    evidence.count = 2
    evidence.first_seen = min(group.first_seen for group in prepared.groups)
    evidence.last_seen = max(group.last_seen for group in prepared.groups) + timedelta(milliseconds=1)
    analyzer = OllamaAnalyzer(Settings(), credentials(), client=FakeClient(analysis.model_dump_json()))

    result = analyzer.analyze(prepared)
    assert result.problems[0].evidence[0].count == 2
    assert result.problems[0].evidence[0].first_seen == min(group.first_seen for group in prepared.groups)
    assert result.problems[0].evidence[0].last_seen == max(group.last_seen for group in prepared.groups)


def test_connection_checks_selected_model_without_chat():
    client = FakeClient(model_names=["qwen3.5:9b"])
    analyzer = OllamaAnalyzer(Settings(), credentials(), client=client)
    assert "найдена" in analyzer.test_connection()
    assert client.chat_kwargs is None


def test_missing_model_is_clear_error():
    analyzer = OllamaAnalyzer(Settings(), credentials(), client=FakeClient(model_names=[]))
    with pytest.raises(AnalyzerError, match="не найдена"):
        analyzer.test_connection()


@pytest.mark.parametrize("content", ["", "  \n"])
def test_empty_ollama_response_is_clear_error(content):
    analyzer = OllamaAnalyzer(Settings(), credentials(), client=FakeClient(content))
    with pytest.raises(AnalyzerError, match="пустой ответ"):
        analyzer.analyze(make_prepared())


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (httpx.TimeoutException("timed out"), "Превышен таймаут"),
        (ConnectionError("connection failed"), "Ollama недоступна"),
        (ResponseError("model is missing", 404), "не найдена"),
    ],
)
def test_ollama_failures_have_specific_messages(error, expected):
    analyzer = OllamaAnalyzer(Settings(), credentials(), client=FakeClient(error=error))
    with pytest.raises(AnalyzerError, match=expected):
        analyzer.analyze(make_prepared())


def test_api_key_is_redacted_from_ollama_error():
    secret = "test-secret-from-ollama-error"
    backend = FakeCredentialBackend()
    backend.values[("ServerHealthAI", "ollama")] = secret
    client = FakeClient(error=RuntimeError(f"Authorization: Bearer {secret}"))
    analyzer = OllamaAnalyzer(Settings(), CredentialStore(backend), client=client)

    with pytest.raises(AnalyzerError) as raised:
        analyzer.analyze(make_prepared())

    assert secret not in str(raised.value)
    assert "[скрыто]" in str(raised.value)


def test_groups_omitted_by_payload_limit_do_not_call_ollama():
    prepared = make_prepared(settings=Settings(max_analysis_chars=1000))
    assert prepared.stats.total_events == 1
    assert prepared.groups == []
    client = FakeClient()
    analyzer = OllamaAnalyzer(Settings(), credentials(), client=client)

    result = analyzer.analyze(prepared)

    assert result.status == OverallStatus.INSUFFICIENT_DATA
    assert client.chat_kwargs is None
    assert DemoAnalyzer().analyze(prepared).status == OverallStatus.INSUFFICIENT_DATA
