# methods
# add_job
# find_jobs
# apply
# advance
# pipeline
from dataclasses import dataclass, replace

from fastapi import APIRouter
from fastapi.exceptions import HTTPException
from src.JobRepository import InMemoryJobRepository, JobRepository, JobAlreadyExistsError, JobNotFoundError
from src.Models import (
    Job,
    JobInput,
    Application,
    ApplicationInput,
    Resume,
    Status,
    InvalidTransitionError,
)
from src.ApplicationRepository import (
    InMemoryApplicationRepository,
    ApplicationRepository,
    AppNotFoundError,
)


@dataclass(frozen=True)
class PipelineRow:
    app_id: str
    job_id: str
    title: str | None
    url: str | None
    resume_path: str | None


class TrackerService:
    def __init__(
        self,
        router: APIRouter | None = None,
        job_repository: JobRepository | None = None,
        application_repository: ApplicationRepository | None = None,
    ):
        self.job_repository = job_repository or InMemoryJobRepository()
        self.application_repository = application_repository or InMemoryApplicationRepository()
        self.router = router
        if router is None:
            return
        # Jobs Routes
        self.router.add_api_route("/jobs", self._post_job, methods=["POST"])
        self.router.add_api_route("/jobs", self.get_jobs_list, methods=["GET"])
        self.router.add_api_route("/jobs/{job_id}", self.get_job, methods=["GET"])
        # Applications Routes
        self.router.add_api_route("/applications", self.get_applications_list, methods=["GET"])
        self.router.add_api_route("/applications/{app_id}", self.get_application, methods=["GET"])
        self.router.add_api_route("/applications/{app_id}/apply", self.apply_to_job, methods=["POST"])
        self.router.add_api_route("/applications/{app_id}/advance", self.advance_application, methods=["POST"])

    def add_job(self, job: JobInput) -> dict[str, str]:
        existing = self.job_repository.find_by_url(job.url)
        if existing is not None:
            raise JobAlreadyExistsError(existing.id)
        job_id = self.job_repository.add(job)
        try:
            app_id = self.application_repository.add(ApplicationInput(job_id=job_id))
        except Exception as exc:
            try:
                self.job_repository.delete(job_id)
            except Exception as cleanup_error:
                raise exc from cleanup_error
            raise
        return {"job_id": job_id, "app_id": app_id}

    def _post_job(self, job: JobInput):
        try:
            return self.add_job(job)
        except JobAlreadyExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    def find_jobs(self) -> list[Job]:
        return self.job_repository.list()

    def get_jobs_list(self):
        return self.find_jobs()

    def get_job(self, job_id: str):
        try:
            return self.job_repository.get(job_id)
        except Exception as e:
            if isinstance(e, JobNotFoundError):
                raise HTTPException(status_code=404, detail=str(e))
            raise HTTPException(status_code=500, detail=str(e))

    def get_applications_list(self):
        return self.application_repository.list()

    def get_application(self, app_id: str):
        try:
            return self.application_repository.get(app_id)
        except Exception as e:
            if isinstance(e, AppNotFoundError):
                raise HTTPException(status_code=404, detail=str(e))
            raise HTTPException(status_code=500, detail=str(e))

    def apply(self, app_id: str, resume_path: str) -> Application:
        return self._transition(app_id, Status.APPLIED, resume_path=resume_path)

    def apply_to_job(self, app_id, resume: Resume):
        try:
            return self.apply(app_id, resume.file_path)
        except AppNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InvalidTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    def advance(self, app_id: str, status: Status) -> Application:
        return self._transition(app_id, status)

    def _transition(
        self,
        app_id: str,
        status: Status,
        resume_path: str | None = None,
    ) -> Application:
        # In-memory get returns the stored object. Copy first so a rejected
        # transition does not change the saved application.
        application = replace(self.application_repository.get(app_id))
        if resume_path is not None:
            application.resume_path = resume_path
        application.advance_to(status)
        self.application_repository.update(application)
        return application

    def advance_application(self, app_id: str, status: Status):
        try:
            return self.advance(app_id, status)
        except AppNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except InvalidTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    def pipeline(self) -> dict[Status, list[PipelineRow]]:
        grouped: dict[Status, list[PipelineRow]] = {status: [] for status in Status}
        for application in self._each_application():
            job = self._job_or_none(application.job_id)
            grouped[application.status].append(
                PipelineRow(
                    app_id=application.id,
                    job_id=application.job_id,
                    title=None if job is None else job.title,
                    url=None if job is None else job.url,
                    resume_path=application.resume_path,
                )
            )
        return grouped

    def _each_application(self) -> list[Application]:
        applications: list[Application] = []
        offset = 0
        while True:
            batch = self.application_repository.list(limit=100, offset=offset)
            applications.extend(batch)
            if len(batch) < 100:
                return applications
            offset += 100

    def _job_or_none(self, job_id: str) -> Job | None:
        try:
            return self.job_repository.get(job_id)
        except JobNotFoundError:
            return None
