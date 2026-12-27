from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.analyzers.base import AnalyzerError
from app.analyzers.ollama import OllamaAnalyzer
from app.config import SettingsError
from app.jobs import JobNotFound
from app.models import AnalysisRequest, ApiKeyPayload, Settings
from app.reporting import ReportNotFound
from app.secrets import CredentialError


router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    return request.app.state.templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"initial_report_id": None},
    )


@router.get("/reports/{report_id}", response_class=HTMLResponse)
def dashboard_report(request: Request, report_id: str):
    return request.app.state.templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"initial_report_id": report_id},
    )


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    return request.app.state.templates.TemplateResponse(request=request, name="settings.html", context={})


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/api/settings")
def get_settings(request: Request):
    try:
        settings = request.app.state.config.load()
        configured = request.app.state.credentials.is_configured()
        return {"settings": settings.model_dump(mode="json"), "api_key_configured": configured}
    except (SettingsError, CredentialError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.put("/api/settings")
def save_settings(settings: Settings, request: Request):
    try:
        request.app.state.config.save(settings)
        request.app.state.logger.setLevel(settings.log_level)
        request.app.state.logger.info(
            "settings_saved host=%s model=%s retention_days=%s",
            settings.ollama_host,
            settings.ollama_model,
            settings.report_retention_days,
        )
        return {"status": "saved"}
    except (OSError, SettingsError) as exc:
        raise HTTPException(status_code=500, detail=f"Не удалось сохранить настройки: {exc}") from exc


@router.put("/api/settings/api-key")
def save_api_key(payload: ApiKeyPayload, request: Request):
    try:
        request.app.state.credentials.set(payload.api_key)
        request.app.state.logger.info("api_key_saved")
        return {"api_key_configured": True}
    except CredentialError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.delete("/api/settings/api-key")
def delete_api_key(request: Request):
    try:
        removed = request.app.state.credentials.delete()
        request.app.state.logger.info("api_key_deleted removed=%s", removed)
        return {"api_key_configured": False, "removed": removed}
    except CredentialError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/api/ollama/test")
def test_ollama(request: Request):
    try:
        settings = request.app.state.config.load()
        analyzer = OllamaAnalyzer(settings, request.app.state.credentials)
        return {"status": "ok", "message": analyzer.test_connection()}
    except (SettingsError, CredentialError, AnalyzerError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/api/analysis", status_code=202)
def start_analysis(analysis_request: AnalysisRequest, request: Request):
    job = request.app.state.jobs.start(analysis_request)
    return job.model_dump(mode="json")


@router.get("/api/jobs/{job_id}")
def get_job(job_id: str, request: Request):
    try:
        return request.app.state.jobs.get(job_id).model_dump(mode="json")
    except JobNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/reports")
def list_reports(request: Request):
    return [summary.model_dump(mode="json") for summary in request.app.state.reports.list()]


@router.get("/api/reports/{report_id}")
def get_report(report_id: str, request: Request):
    try:
        return request.app.state.reports.get(report_id).model_dump(mode="json")
    except ReportNotFound as exc:
        status_code = 404 if "не найден" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
