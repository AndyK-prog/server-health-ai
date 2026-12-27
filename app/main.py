from __future__ import annotations

import os
import sys
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from app import __version__
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.collector import EventCollector, WindowsEventCollector
from app.config import ConfigStore
from app.jobs import JobManager
from app.logging_config import configure_logging
from app.reporting import ReportStore
from app.secrets import CredentialStore
from app.service import AnalysisService
from app.web.routes import router


def resolve_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "app"
    return Path(__file__).resolve().parent


def resolve_data_dir(project_dir: Path) -> Path:
    configured = os.environ.get("SERVER_HEALTH_DATA_DIR")
    if configured:
        return Path(configured)
    if getattr(sys, "frozen", False):
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        return base / "ServerHealthAI"
    return project_dir / "data"


def create_app(
    data_dir: Path | None = None,
    collector_factory: Callable[[], EventCollector] | None = None,
    credentials: CredentialStore | None = None,
) -> FastAPI:
    app_dir = resolve_app_dir()
    project_dir = app_dir.parent
    resolved_data_dir = data_dir or resolve_data_dir(project_dir)
    reports_dir = resolved_data_dir / "reports"
    logs_dir = resolved_data_dir / "logs"
    reports_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    config = ConfigStore(resolved_data_dir / "settings.json")
    try:
        log_level = config.load().log_level
    except Exception:
        log_level = "INFO"
    logger = configure_logging(logs_dir, log_level)
    reports = ReportStore(reports_dir, logger)
    credential_store = credentials or CredentialStore()
    collector = collector_factory or (lambda: WindowsEventCollector(logger))
    service = AnalysisService(config, reports, credential_store, collector, logger)
    jobs = JobManager(service, logger)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info(
            "application_started version=%s build=%s data_dir=%s",
            __version__,
            "frozen" if getattr(sys, "frozen", False) else "source",
            resolved_data_dir,
        )
        try:
            settings = config.load()
            removed = reports.purge_expired(settings.report_retention_days)
            if removed:
                logger.info("startup_report_cleanup removed=%s", removed)
        except Exception as exc:
            logger.error("startup_cleanup_failed error=%s", exc)
        try:
            yield
        finally:
            logger.info("application_stopping")
            jobs.shutdown()
            logger.info("application_stopped")

    application = FastAPI(title="Server Health AI", version=__version__, lifespan=lifespan)
    application.state.config = config
    application.state.reports = reports
    application.state.credentials = credential_store
    application.state.logger = logger
    application.state.jobs = jobs
    application.state.templates = Jinja2Templates(directory=app_dir / "web" / "templates")
    application.state.templates.env.globals["app_version"] = __version__
    application.mount("/static", StaticFiles(directory=app_dir / "web" / "static"), name="static")
    application.include_router(router)
    return application


app = create_app()


def run() -> None:
    uvicorn.run(app, host="127.0.0.1", port=8000, reload=False)


if __name__ == "__main__":
    run()
