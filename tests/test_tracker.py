from datetime import datetime

import pytest

from src.ApplicationRepository import (
    InMemoryApplicationRepository,
    SqliteApplicationRepository,
)
from src.JobRepository import (
    InMemoryJobRepository,
    JobAlreadyExistsError,
    SqliteJobRepository,
)
from src.Models import (
    ApplicationInput,
    InvalidTransitionError,
    JobInput,
    Seniority,
    Status,
    WorkMode,
)
from src.TrackerService import TrackerService


def _job(**overrides) -> JobInput:
    fields = dict(
        title="Software Engineer",
        url="https://example.com/jobs/1",
        org_id="org-1",
        seniority=Seniority.ENTRY,
        workmode=WorkMode.REMOTE,
    )
    fields.update(overrides)
    return JobInput(**fields)


@pytest.fixture(params=["memory", "sqlite"])
def repos(request):
    if request.param == "memory":
        yield InMemoryJobRepository(), InMemoryApplicationRepository()
        return
    jobs = SqliteJobRepository(":memory:")
    applications = SqliteApplicationRepository(":memory:")
    try:
        yield jobs, applications
    finally:
        jobs.close()
        applications.close()


@pytest.fixture
def service(repos):
    jobs, applications = repos
    return TrackerService(job_repository=jobs, application_repository=applications)


class _FailingAdd:
    def __init__(self, inner):
        self._inner = inner

    def add(self, app):
        raise RuntimeError("disk full")

    def __getattr__(self, name):
        return getattr(self._inner, name)


class _FailingDelete:
    def __init__(self, inner):
        self._inner = inner

    def delete(self, job_id):
        raise RuntimeError(f"delete failed for {job_id}")

    def __getattr__(self, name):
        return getattr(self._inner, name)


def test_add_job_creates_a_saved_application(service):
    created = service.add_job(_job())
    application = service.application_repository.get(created["app_id"])
    assert application.job_id == created["job_id"]
    assert application.status == Status.SAVED
    assert application.resume_path is None


def test_add_job_rejects_duplicate_url_past_the_list_page(service):
    original = "https://example.com/jobs/original"
    service.add_job(_job(url=original, posted_at=datetime(2026, 1, 1)))
    for index in range(100):
        service.add_job(_job(url=f"https://example.com/jobs/{index}"))

    assert all(job.url != original for job in service.job_repository.list())
    with pytest.raises(JobAlreadyExistsError):
        service.add_job(_job(url=original))


def test_add_job_keeps_the_insert_error_when_cleanup_fails(repos):
    jobs, applications = repos
    tracker = TrackerService(
        job_repository=_FailingDelete(jobs),
        application_repository=_FailingAdd(applications),
    )
    with pytest.raises(RuntimeError, match="disk full") as caught:
        tracker.add_job(_job())
    assert caught.value.__cause__ is None
    assert any("delete failed" in note for note in caught.value.__notes__)


def test_add_job_removes_the_job_when_the_application_cannot_be_saved(repos):
    jobs, applications = repos
    tracker = TrackerService(
        job_repository=jobs,
        application_repository=_FailingAdd(applications),
    )
    with pytest.raises(RuntimeError, match="disk full"):
        tracker.add_job(_job())
    assert jobs.list() == []


def test_apply_sets_resume_and_moves_to_applied(service):
    created = service.add_job(_job())
    application = service.apply(created["app_id"], "resumes/acme.pdf")
    assert application.status == Status.APPLIED
    assert application.resume_path == "resumes/acme.pdf"
    assert application.applied_at is not None

    stored = service.application_repository.get(created["app_id"])
    assert stored == application


def test_second_apply_leaves_the_stored_application_unchanged(service):
    created = service.add_job(_job())
    service.apply(created["app_id"], "resumes/one.pdf")
    with pytest.raises(InvalidTransitionError):
        service.apply(created["app_id"], "resumes/two.pdf")
    stored = service.application_repository.get(created["app_id"])
    assert stored.resume_path == "resumes/one.pdf"
    assert stored.status == Status.APPLIED


def test_advance_follows_allowed_transitions(service):
    created = service.add_job(_job())
    service.apply(created["app_id"], "resumes/acme.pdf")
    application = service.advance(created["app_id"], Status.INTERVIEWING)
    assert application.status == Status.INTERVIEWING


def test_advance_rejects_an_invalid_transition(service):
    created = service.add_job(_job())
    with pytest.raises(InvalidTransitionError):
        service.advance(created["app_id"], Status.OFFERED)
    stored = service.application_repository.get(created["app_id"])
    assert stored.status == Status.SAVED


def test_pipeline_groups_applications_by_status(service):
    created = service.add_job(_job())
    service.apply(created["app_id"], "resumes/acme.pdf")
    board = service.pipeline()
    assert board[Status.SAVED] == []
    assert len(board[Status.APPLIED]) == 1
    row = board[Status.APPLIED][0]
    assert row.app_id == created["app_id"]
    assert row.job_id == created["job_id"]
    assert row.title == "Software Engineer"
    assert row.url == "https://example.com/jobs/1"
    assert row.resume_path == "resumes/acme.pdf"


def test_pipeline_leaves_title_blank_when_the_job_is_missing(service):
    service.application_repository.add(ApplicationInput(job_id="missing-job"))
    row = service.pipeline()[Status.SAVED][0]
    assert row.job_id == "missing-job"
    assert row.title is None
    assert row.url is None


def test_pipeline_includes_applications_past_the_first_page(service):
    for index in range(101):
        service.add_job(_job(url=f"https://example.com/jobs/{index}"))
    saved = service.pipeline()[Status.SAVED]
    assert len(saved) == 101
