"""Admin jobs run the same operations as the CLI, one at a time, and report failures."""

import threading
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from kb.admin import AdminContext, BusyError, JobKind, JobRunner, JobStatus
from kb.api import create_app
from kb.config import SYNTHETIC_SEED, database_url
from kb.embed import FakeEmbedder
from synthetic.generate import generate
from tests.db_helpers import temp_schema

TOKEN = "s3cret-admin-token-for-tests"
HEADERS = {"X-Admin-Token": TOKEN}
SCHEMA, SOURCE_SCHEMA = "kb_test_admin", "kb_test_admin_src"
REPO = Path(__file__).resolve().parents[1]


def connect() -> psycopg.Connection:
    return psycopg.connect(database_url())


@pytest.fixture
def api(db_conn: psycopg.Connection, tmp_path: Path) -> Iterator[TestClient]:
    data = tmp_path / "data"
    generate(data, SYNTHETIC_SEED)
    app = create_app(
        embedder=FakeEmbedder(), glossary={}, connect=connect, schema=SCHEMA,
        data_dir=data, evals_dir=tmp_path / "evals" / "results",
        queries_path=REPO / "evals" / "queries.yaml", admin_token=TOKEN,
        source_schema=SOURCE_SCHEMA,
    )  # fmt: skip
    with temp_schema(db_conn, SCHEMA), temp_schema(db_conn, SOURCE_SCHEMA):
        yield TestClient(app)


def run(api: TestClient, kind: str, note: str = "") -> dict:
    started = api.post("/admin/jobs", json={"kind": kind, "note": note}, headers=HEADERS)
    assert started.status_code == 202, started.text
    api.app.state.jobs.wait(started.json()["id"])
    return api.get(f"/admin/jobs/{started.json()['id']}", headers=HEADERS).json()


@pytest.mark.db
def test_ingest_refresh_and_eval_from_the_api(api: TestClient, tmp_path: Path) -> None:
    ingested = run(api, "ingest")
    assert ingested["status"] == "succeeded", ingested["error"]
    assert ingested["result"]["chunks_out"] > 0 and ingested["result"]["dropped"] == 9

    refreshed = run(api, "refresh")
    assert refreshed["status"] == "succeeded"
    assert refreshed["result"]["chunks_written"] == 0  # nothing changed since the ingest

    evaluated = run(api, "eval", note="from test")
    assert evaluated["status"] == "succeeded", evaluated["error"]
    [result] = evaluated["result"]["results"]
    assert result["config_name"] == "default" and result["metrics"]["leak_rate"] == 0
    assert (tmp_path / "evals" / "results" / f"{result['id']}.json").exists()
    experiments = (tmp_path / "evals" / "EXPERIMENTS.md").read_text()
    assert "via admin UI · from test" in experiments

    history = api.get("/admin/jobs", headers=HEADERS).json()
    assert [job["kind"] for job in history] == ["eval", "refresh", "ingest"]


@pytest.mark.db
def test_failed_job_reports_its_error(api: TestClient) -> None:
    job = run(api, "refresh")  # nothing indexed yet in this schema
    assert job["status"] == "failed"
    assert "kb ingest" in job["error"]
    assert job["finished_at"] is not None


def test_generate_data_job(tmp_path: Path) -> None:
    runner = JobRunner(
        AdminContext(data_dir=tmp_path, evals_dir=tmp_path, queries_path=tmp_path,
                     schema="unused", connect=connect, embedder=FakeEmbedder())
    )  # fmt: skip
    job = runner.wait(runner.start(JobKind.GENERATE_DATA).id)
    assert job.status is JobStatus.SUCCEEDED and job.result == {"files": 19}
    assert (tmp_path / "sources.yaml").exists()


def test_only_one_job_at_a_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    release = threading.Event()
    runner = JobRunner(
        AdminContext(data_dir=tmp_path, evals_dir=tmp_path, queries_path=tmp_path,
                     schema="unused", connect=connect, embedder=FakeEmbedder())
    )  # fmt: skip

    def slow(job):  # noqa: ANN001, ANN202
        release.wait(5)
        return {"files": 0}

    monkeypatch.setattr(runner, "_generate_data", slow)
    first = runner.start(JobKind.GENERATE_DATA)
    with pytest.raises(BusyError):
        runner.start(JobKind.INGEST)
    release.set()
    assert runner.wait(first.id).status is JobStatus.SUCCEEDED
    runner.wait(runner.start(JobKind.GENERATE_DATA).id)  # free again afterwards
