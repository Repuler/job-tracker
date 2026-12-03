from pathlib import Path

from typer.testing import CliRunner

from src.cli import app

runner = CliRunner()


def _value(output: str, key: str) -> str:
    prefix = f"{key}="
    for line in output.splitlines():
        if line.startswith(prefix):
            return line[len(prefix):]
    raise AssertionError(output)


def _apply(app_id: str, resume: str = "resumes/acme.pdf"):
    result = runner.invoke(app, ["apply", app_id, "--resume", resume])
    assert result.exit_code == 0, result.output
    return result


def _add_job(url: str = "https://example.com/jobs/1") -> dict[str, str]:
    result = runner.invoke(
        app,
        [
            "add-job",
            "--title",
            "Software Engineer",
            "--url",
            url,
            "--org-id",
            "org-1",
            "--seniority",
            "entry",
            "--workmode",
            "remote",
        ],
    )
    assert result.exit_code == 0, result.output
    return {
        "job_id": _value(result.output, "job_id"),
        "app_id": _value(result.output, "app_id"),
    }


def test_only_cli_builds_the_jobs_database():
    root = Path(__file__).resolve().parents[1] / "src"
    hits = []
    for path in root.rglob("*.py"):
        text = path.read_text()
        if 'SqliteJobRepository("jobs.db")' in text or "SqliteJobRepository('jobs.db')" in text:
            hits.append(path.name)
    assert hits == ["cli.py"]


def test_help_lists_tracker_commands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for name in ("add-job", "list", "apply", "advance", "pipeline"):
        assert name in result.output


def test_list_shows_the_added_job(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    created = _add_job()

    listed = runner.invoke(app, ["list"])
    assert listed.exit_code == 0
    assert created["job_id"] in listed.output
    assert "Software Engineer" in listed.output
    assert "entry" in listed.output
    assert "remote" in listed.output


def test_new_job_starts_in_saved(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    created = _add_job()
    assert (tmp_path / "jobs.db").exists()
    assert not (tmp_path / "applications.db").exists()

    board = runner.invoke(app, ["pipeline"])
    assert board.exit_code == 0
    saved, applied = board.output.split("applied", 1)
    assert created["app_id"] in saved
    assert created["app_id"] not in applied


def test_apply_sets_resume_and_status(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    created = _add_job()

    applied = _apply(created["app_id"])
    assert _value(applied.output, "status") == "applied"
    assert _value(applied.output, "resume_path") == "resumes/acme.pdf"


def test_advance_moves_status(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    created = _add_job()
    _apply(created["app_id"])

    interviewing = runner.invoke(
        app,
        ["advance", created["app_id"], "--status", "interviewing"],
    )
    assert interviewing.exit_code == 0, interviewing.output
    assert _value(interviewing.output, "status") == "interviewing"


def test_pipeline_shows_the_job_under_its_status(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    created = _add_job()
    _apply(created["app_id"])
    interviewing = runner.invoke(
        app,
        ["advance", created["app_id"], "--status", "interviewing"],
    )
    assert interviewing.exit_code == 0, interviewing.output

    board = runner.invoke(app, ["pipeline"])
    assert board.exit_code == 0
    after_interviewing = board.output.split("interviewing", 1)[1]
    assert created["app_id"] in after_interviewing
    assert "Software Engineer" in after_interviewing


def test_add_job_rejects_duplicate_url(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _add_job()
    again = runner.invoke(
        app,
        [
            "add-job",
            "--title",
            "Software Engineer",
            "--url",
            "https://example.com/jobs/1",
            "--org-id",
            "org-1",
            "--seniority",
            "mid",
            "--workmode",
            "hybrid",
        ],
    )
    assert again.exit_code == 1
    assert "already exists" in again.output

    listed = runner.invoke(app, ["list"])
    assert listed.output.count("Software Engineer") == 1


def test_advance_rejects_an_invalid_transition(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    created = _add_job()
    result = runner.invoke(
        app,
        ["advance", created["app_id"], "--status", "offered"],
    )
    assert result.exit_code == 1
    assert "Can't move from saved to offered" in result.output


def test_apply_missing_application(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["apply", "missing", "--resume", "resumes/acme.pdf"])
    assert result.exit_code == 1
    assert "Application missing not found" in result.output


def test_enum_options_accept_mixed_case(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    created = runner.invoke(
        app,
        [
            "add-job",
            "--title",
            "Software Engineer",
            "--url",
            "https://example.com/jobs/1",
            "--org-id",
            "org-1",
            "--seniority",
            "Senior",
            "--workmode",
            "REMOTE",
        ],
    )
    assert created.exit_code == 0, created.output
    app_id = _value(created.output, "app_id")
    _apply(app_id)
    advanced = runner.invoke(app, ["advance", app_id, "--status", "Interviewing"])
    assert advanced.exit_code == 0, advanced.output
    assert _value(advanced.output, "status") == "interviewing"

    listed = runner.invoke(app, ["list"])
    assert "senior" in listed.output
    assert "remote" in listed.output


def test_add_job_rejects_unknown_seniority(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        [
            "add-job",
            "--title",
            "Software Engineer",
            "--url",
            "https://example.com/jobs/1",
            "--org-id",
            "org-1",
            "--seniority",
            "principal",
            "--workmode",
            "remote",
        ],
    )
    assert result.exit_code == 2
    assert not (tmp_path / "jobs.db").exists()
