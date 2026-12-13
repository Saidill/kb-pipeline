"""Admin jobs: run the CLI operations (generate data, ingest, refresh, eval) from the API.

Each job calls exactly the same functions as the `kb` commands, in a background thread,
one job at a time. Admin is an operator view, like the CLI: it sees every source, so it is
protected by a token (`KB_ADMIN_TOKEN`) and switched off entirely when no token is set.
"""

import hmac
import threading
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import psycopg

from kb.config import SOURCE_DB_SCHEMA, SYNTHETIC_SEED
from kb.embed import Embedder
from kb.evaluate import append_experiment, run_eval, save_result, summary_text
from kb.ingest import format_report, ingest
from kb.refresh import format_refresh, governed_families, refresh, stale_report
from kb.search import COMPARE_ORDER, CONFIGS
from kb.sources import load_sources
from kb.tagging import load_glossary

MIN_TOKEN_LENGTH = 16
MAX_HISTORY = 50


class JobKind(StrEnum):
    GENERATE_DATA = "generate_data"
    INGEST = "ingest"
    REFRESH = "refresh"
    EVAL = "eval"
    EVAL_COMPARE = "eval_compare"


class JobStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class BusyError(RuntimeError):
    """Another job is still running."""


def admin_enabled(token: str | None) -> bool:
    """Admin is on only with a configured token of a sensible length."""
    return token is not None and len(token) >= MIN_TOKEN_LENGTH


def token_matches(expected: str | None, given: str | None) -> bool:
    """Constant-time comparison, so response time does not reveal how much matched."""
    if not admin_enabled(expected) or not given:
        return False
    return hmac.compare_digest(expected.encode(), given.encode())  # type: ignore[union-attr]


@dataclass
class Job:
    id: str
    kind: JobKind
    note: str
    started_at: datetime
    status: JobStatus = JobStatus.RUNNING
    finished_at: datetime | None = None
    log: list[str] = field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "note": self.note,
            "status": self.status.value,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "log": list(self.log),
            "result": self.result,
            "error": self.error,
        }


@dataclass(frozen=True)
class AdminContext:
    """Everything a job needs: the same paths and connections as the API."""

    data_dir: Path
    evals_dir: Path
    queries_path: Path
    schema: str
    connect: Callable[[], psycopg.Connection]
    embedder: Embedder
    source_schema: str = SOURCE_DB_SCHEMA
    repo: Path = Path(".")


class JobRunner:
    """Runs one job at a time in a background thread and keeps a short history in memory.
    Results that matter are stored anyway (index runs in Postgres, eval files on disk)."""

    def __init__(self, context: AdminContext) -> None:
        self.context = context
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._threads: dict[str, threading.Thread] = {}

    def start(self, kind: JobKind, note: str = "") -> Job:
        with self._lock:
            if any(job.status is JobStatus.RUNNING for job in self._jobs.values()):
                raise BusyError("another job is still running")
            job = Job(id=uuid.uuid4().hex[:12], kind=kind, note=note, started_at=datetime.now(UTC))
            self._jobs[job.id] = job
            while len(self._jobs) > MAX_HISTORY:
                self._jobs.pop(next(iter(self._jobs)))
            thread = threading.Thread(target=self._run, args=(job,), daemon=True)
            self._threads[job.id] = thread
        thread.start()
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def recent(self) -> list[Job]:
        return sorted(self._jobs.values(), key=lambda job: job.started_at, reverse=True)

    def wait(self, job_id: str, timeout: float = 120) -> Job:
        """Block until a job finishes (for tests and scripts)."""
        thread = self._threads.get(job_id)
        if thread is not None:
            thread.join(timeout)
        job = self._jobs[job_id]
        if job.status is JobStatus.RUNNING:
            raise TimeoutError(f"job {job_id} still running after {timeout}s")
        return job

    def _run(self, job: Job) -> None:
        steps = {
            JobKind.GENERATE_DATA: self._generate_data,
            JobKind.INGEST: self._ingest,
            JobKind.REFRESH: self._refresh,
            JobKind.EVAL: lambda j: self._eval(j, ["default"]),
            JobKind.EVAL_COMPARE: lambda j: self._eval(j, COMPARE_ORDER),
        }
        try:
            job.result = steps[job.kind](job)
            job.status = JobStatus.SUCCEEDED
            job.log.append("Selesai.")
        except Exception as error:  # report any failure in the job instead of losing it
            job.status = JobStatus.FAILED
            job.error = f"{type(error).__name__}: {error}"
            job.log.append(f"Gagal: {job.error}")
            job.log.extend(traceback.format_exc().splitlines()[-6:])
        finally:
            job.finished_at = datetime.now(UTC)

    # ---------- the jobs ----------

    def _generate_data(self, job: Job) -> dict[str, Any]:
        from synthetic.generate import generate  # same import as `kb generate-data`

        job.log.append(f"Membuat data sintetis di {self.context.data_dir} (seed {SYNTHETIC_SEED})…")
        files = generate(self.context.data_dir, SYNTHETIC_SEED)
        job.log.append(
            f"{len(files)} file ditulis. Jalankan Ingest supaya indeks memakai data ini."
        )
        return {"files": len(files)}

    def _ingest(self, job: Job) -> dict[str, Any]:
        job.log.append("Load → clean → dedup → chunk → tag → embed → simpan (full rebuild)…")
        with self.context.connect() as conn:
            summary, result = ingest(
                self.context.data_dir,
                conn,
                self.context.embedder,
                schema=self.context.schema,
                source_schema=self.context.source_schema,
            )
        job.log.extend(format_report(summary, result).splitlines())
        return {
            "run_id": summary.run_id,
            "documents_in": summary.documents_in,
            "chunks_out": summary.chunks_out,
            "dropped": summary.dropped,
            "fixed": summary.fixed,
        }

    def _refresh(self, job: Job) -> dict[str, Any]:
        job.log.append("Membandingkan sumber dengan indeks; hanya yang berubah di-embed ulang…")
        with self.context.connect() as conn:
            result = refresh(
                self.context.data_dir,
                conn,
                self.context.embedder,
                schema=self.context.schema,
                source_schema=self.context.source_schema,
            )
        stale = stale_report(
            load_sources(self.context.data_dir / "sources.yaml"),
            governed_families(self.context.data_dir),
        )
        job.log.extend(format_refresh(result, stale).splitlines())
        return {
            "run_id": result.run_id,
            "file_changed": result.file_changed,
            "result_changed": result.result_changed,
            "removed": result.removed,
            "unchanged": result.unchanged,
            "chunks_written": result.chunks_written,
            "stale": len(stale),
        }

    def _eval(self, job: Job, configs: list[str]) -> dict[str, Any]:
        glossary = load_glossary(self.context.data_dir / "glossary.yaml")
        note = " · ".join(part for part in ("via admin UI", job.note) if part)
        results = []
        with self.context.connect() as conn:
            for name in configs:
                job.log.append(f"Evaluasi konfigurasi {name}…")
                run = run_eval(
                    conn,
                    data_dir=self.context.data_dir,
                    queries_path=self.context.queries_path,
                    search_config=CONFIGS[name],
                    embedder=self.context.embedder,
                    glossary=glossary,
                    note=note,
                    repo=self.context.repo,
                    schema=self.context.schema,
                )
                path = save_result(run, self.context.evals_dir)
                append_experiment(run, path, self.context.evals_dir.parent / "EXPERIMENTS.md")
                job.log.extend(summary_text(run).splitlines())
                job.log.append(f"  tersimpan: {path.name}")
                results.append(
                    {
                        "id": path.stem,
                        "config_name": name,
                        "metrics": run.metrics.model_dump(exclude={"hit_at_5_by_tag", "counts"}),
                    }
                )
        if any(r["metrics"]["leak_rate"] > 0 for r in results):
            job.log.append("PERMISSION LEAK DETECTED: hentikan pekerjaan lain dan perbaiki dulu.")
        return {"results": results}
