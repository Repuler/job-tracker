"""Typer CLI over TrackerService.

This module is the only place that builds SqliteJobRepository("jobs.db").
"""

from contextlib import contextmanager
from datetime import datetime
from typing import NoReturn

import typer

from src.ApplicationRepository import AppNotFoundError, SqliteApplicationRepository
from src.JobRepository import JobAlreadyExistsError, SqliteJobRepository
from src.Models import InvalidTransitionError, JobInput, Seniority, Status, WorkMode
from src.TrackerService import TrackerService

app = typer.Typer(help="Track job applications.", no_args_is_help=True)


@contextmanager
def _service():
    jobs = SqliteJobRepository("jobs.db")
    applications = SqliteApplicationRepository("jobs.db")
    try:
        yield TrackerService(
            job_repository=jobs,
            application_repository=applications,
        )
    finally:
        jobs.close()
        applications.close()


def _posted_at(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise typer.BadParameter("use an ISO date, for example 2026-11-10") from exc


def _reject(exc: Exception) -> NoReturn:
    typer.echo(str(exc), err=True)
    raise typer.Exit(code=1) from exc


@app.command("add-job")
def add_job(
    title: str = typer.Option(..., "--title"),
    url: str = typer.Option(..., "--url"),
    org_id: str = typer.Option(..., "--org-id"),
    seniority: Seniority = typer.Option(..., "--seniority", case_sensitive=False),
    workmode: WorkMode = typer.Option(..., "--workmode", case_sensitive=False),
    location: str | None = typer.Option(None, "--location"),
    source: str | None = typer.Option(None, "--source"),
    description: str | None = typer.Option(None, "--description"),
    salary_min: int | None = typer.Option(None, "--salary-min"),
    salary_max: int | None = typer.Option(None, "--salary-max"),
    posted_at: str | None = typer.Option(None, "--posted-at", help="ISO date"),
) -> None:
    """Save a job and open a saved application for it."""
    job = JobInput(
        title=title,
        url=url,
        org_id=org_id,
        seniority=seniority,
        workmode=workmode,
        location=location,
        source=source,
        description=description,
        salary_min=salary_min,
        salary_max=salary_max,
        posted_at=_posted_at(posted_at),
    )
    with _service() as service:
        try:
            created = service.add_job(job)
        except JobAlreadyExistsError as exc:
            _reject(exc)
    typer.echo(f"job_id={created['job_id']}")
    typer.echo(f"app_id={created['app_id']}")


@app.command("list")
def list_jobs() -> None:
    """List saved jobs."""
    with _service() as service:
        jobs = service.find_jobs()
    if not jobs:
        typer.echo("No jobs.")
        return
    for job in jobs:
        typer.echo(
            "\t".join(
                [
                    job.id,
                    job.title,
                    job.org_id,
                    job.seniority.value,
                    job.workmode.value,
                    job.url,
                ]
            )
        )


@app.command("apply")
def apply(
    app_id: str = typer.Argument(..., help="Application id"),
    resume: str = typer.Option(..., "--resume", help="Path to the resume file"),
) -> None:
    """Attach a resume and mark the application applied."""
    with _service() as service:
        try:
            application = service.apply(app_id, resume)
        except (AppNotFoundError, InvalidTransitionError) as exc:
            _reject(exc)
    typer.echo(f"app_id={application.id}")
    typer.echo(f"status={application.status.value}")
    typer.echo(f"resume_path={application.resume_path}")


@app.command("advance")
def advance(
    app_id: str = typer.Argument(..., help="Application id"),
    status: Status = typer.Option(..., "--status", case_sensitive=False),
) -> None:
    """Move an application to the next status."""
    with _service() as service:
        try:
            application = service.advance(app_id, status)
        except (AppNotFoundError, InvalidTransitionError) as exc:
            _reject(exc)
    typer.echo(f"app_id={application.id}")
    typer.echo(f"status={application.status.value}")


@app.command("pipeline")
def pipeline() -> None:
    """Show applications grouped by status."""
    with _service() as service:
        board = service.pipeline()
    for status, rows in board.items():
        typer.echo(status.value)
        if not rows:
            typer.echo("  (none)")
            continue
        for row in rows:
            typer.echo(f"  {row.app_id}\t{row.title or ''}\t{row.url or ''}")


if __name__ == "__main__":
    app()
