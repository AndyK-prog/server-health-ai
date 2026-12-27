from __future__ import annotations

import json

import httpx
from ollama import Client, ResponseError
from pydantic import ValidationError

from app.analyzers.base import AnalyzerError, insufficient_data_analysis
from app.models import (
    AIAnalysis,
    Evidence,
    ModelAnalysis,
    PreparedEvents,
    Problem,
    Settings,
)
from app.redaction import safe_error
from app.secrets import CredentialStore


SYSTEM_PROMPT = """Ты анализируешь подготовленную статистику журнала Windows System.
Отвечай на русском языке и строго по переданной JSON-схеме.
Используй только факты из данных пользователя. Не выдумывай Event ID, источники,
причины или доказательства.
В evidence указывай только пару provider и event_id из выбранной исходной группы.
Не указывай количество и время: приложение само вычислит их по исходным группам.
Если несколько групп имеют одинаковые provider и event_id, приложение корректно
объединит их при формировании доказательства.
Если данных недостаточно, установи status=insufficient_data и объясни ограничение.
Рекомендации должны быть проверками для администратора, а не автоматическими действиями.
"""


class OllamaAnalyzer:
    name = "OllamaAnalyzer"

    def __init__(self, settings: Settings, credentials: CredentialStore, client: Client | None = None):
        self.settings = settings
        self.credentials = credentials
        self.model = settings.ollama_model
        self._client = client

    @property
    def client(self) -> Client:
        if self._client is None:
            headers = None
            api_key = self.credentials.get()
            if api_key:
                headers = {"Authorization": f"Bearer {api_key}"}
            self._client = Client(
                host=self.settings.ollama_host,
                timeout=self.settings.ollama_timeout,
                headers=headers,
            )
        return self._client

    def test_connection(self) -> str:
        try:
            response = self.client.list()
            names = [model.model for model in response.models if model.model]
            if self.model not in names and f"{self.model}:latest" not in names:
                available = ", ".join(names) if names else "нет установленных моделей"
                raise AnalyzerError(f"Модель {self.model} не найдена. Доступно: {available}")
            return f"Ollama доступна; модель {self.model} найдена. Модель не загружалась для этой проверки."
        except AnalyzerError:
            raise
        except Exception as exc:
            raise self._operation_error(exc, "проверке подключения") from exc

    def analyze(self, prepared: PreparedEvents) -> AIAnalysis:
        if prepared.stats.total_events == 0:
            return insufficient_data_analysis("За выбранный период события для анализа не найдены.")
        if not prepared.groups:
            return insufficient_data_analysis(
                "События собраны, но ни одна группа не поместилась в установленное ограничение данных анализа."
            )

        payload = prepared.model_dump(mode="json")
        try:
            response = self.client.chat(
                model=self.model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": "Проанализируй эти подготовленные данные:\n" + json.dumps(payload, ensure_ascii=False),
                    },
                ],
                format=ModelAnalysis.model_json_schema(),
                stream=False,
                think=False,
                options={"temperature": 0.0},
                keep_alive=0,
            )
            content = response.message.content
            if not content or not content.strip():
                raise AnalyzerError("Ollama вернула пустой ответ")
            model_analysis = ModelAnalysis.model_validate_json(content)
            return self._materialize_analysis(model_analysis, prepared)
        except AnalyzerError:
            raise
        except ValidationError as exc:
            raise AnalyzerError(f"Ответ модели не соответствует схеме отчёта: {exc.error_count()} ошибок") from exc
        except Exception as exc:
            raise self._operation_error(exc, "анализе") from exc

    @staticmethod
    def _materialize_analysis(model_analysis: ModelAnalysis, prepared: PreparedEvents) -> AIAnalysis:
        groups_by_key: dict[tuple[str, int], list] = {}
        for group in prepared.groups:
            groups_by_key.setdefault((group.provider, group.event_id), []).append(group)

        problems: list[Problem] = []
        for model_problem in model_analysis.problems:
            evidence_items: list[Evidence] = []
            seen_keys: set[tuple[str, int]] = set()
            for reference in model_problem.evidence:
                key = (reference.provider, reference.event_id)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                matching = groups_by_key.get(key)
                if not matching:
                    raise AnalyzerError(
                        "Модель указала источник или Event ID, которого нет в исходных данных: "
                        f"provider={reference.provider!r}, event_id={reference.event_id}"
                    )
                evidence_items.append(
                    Evidence(
                        provider=reference.provider,
                        event_id=reference.event_id,
                        count=sum(group.count for group in matching),
                        first_seen=min(group.first_seen for group in matching),
                        last_seen=max(group.last_seen for group in matching),
                    )
                )
            problems.append(
                Problem(
                    title=model_problem.title,
                    severity=model_problem.severity,
                    description=model_problem.description,
                    evidence=evidence_items,
                    possible_causes=model_problem.possible_causes,
                    recommended_checks=model_problem.recommended_checks,
                )
            )

        return AIAnalysis(
            status=model_analysis.status,
            summary=model_analysis.summary,
            problems=problems,
            uncertainties=model_analysis.uncertainties,
        )

    def _safe_error(self, exc: Exception) -> str:
        try:
            api_key = self.credentials.get()
        except Exception:
            api_key = None
        return safe_error(exc, [api_key], limit=500)

    def _operation_error(self, exc: Exception, operation: str) -> AnalyzerError:
        reason = self._safe_error(exc)
        if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
            return AnalyzerError(
                f"Превышен таймаут {self.settings.ollama_timeout:g} с при {operation}. "
                "Проверьте нагрузку на Ollama и при необходимости увеличьте таймаут."
            )
        if isinstance(exc, ConnectionError):
            return AnalyzerError(
                f"Ollama недоступна при {operation}. Проверьте адрес {self.settings.ollama_host} "
                f"и что служба запущена. Причина: {reason}"
            )
        if isinstance(exc, ResponseError):
            if exc.status_code == 404 and operation == "анализе":
                return AnalyzerError(f"Модель {self.model} не найдена или не может быть загружена: {reason}")
            return AnalyzerError(f"Ollama вернула ошибку при {operation}: {reason}")
        return AnalyzerError(f"Ошибка при {operation}: {reason}")
