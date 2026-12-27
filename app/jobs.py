from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Callable
from uuid import uuid4

from app.models import AnalysisRequest, Job, JobStatus, Report
from app.service import AnalysisService


class JobNotFound(RuntimeError):
    pass


class JobManager:
    def __init__(self, service: AnalysisService, logger: logging.Logger):
        self.service = service
        self.logger = logger
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="server-health-analysis")

    def start(self, request: AnalysisRequest) -> Job:
        job = Job(id=str(uuid4()), created_at=datetime.now(UTC))
        with self._lock:
            self._jobs[job.id] = job
        self._executor.submit(self._run, job.id, request)
        return job

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise JobNotFound("Операция не найдена")
            return job.model_copy(deep=True)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _update(self, job_id: str, **changes: object) -> None:
        with self._lock:
            job = self._jobs[job_id]
            self._jobs[job_id] = job.model_copy(update=changes)

    def _run(self, job_id: str, request: AnalysisRequest) -> None:
        self._update(job_id, status=JobStatus.RUNNING, stage="collecting", started_at=datetime.now(UTC))
        try:
            report: Report = self.service.execute(
                request,
                report_id=job_id,
                progress=lambda stage: self._update(job_id, stage=stage),
            )
            self._update(
                job_id,
                status=JobStatus.COMPLETED,
                stage="completed",
                report_id=report.id,
                finished_at=datetime.now(UTC),
            )
        except Exception as exc:
            self.logger.exception("job_failed report_id=%s error_type=%s", job_id, type(exc).__name__)
            self._update(
                job_id,
                status=JobStatus.FAILED,
                stage="failed",
                error=str(exc)[:1000],
                finished_at=datetime.now(UTC),
            )
