"""FastAPI endpoints: search plus read-only views for the Retrieval Explorer UI.

A thin layer: access rules live in `search()` and `kb.explorer`, never here or in the UI.
Every endpoint that can reveal documents takes a required role. The role is a query
parameter because the MVP has no authentication; in a real deployment it must come from the
identity provider (SSO), never from the client.
"""

import os
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Annotated, Any

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from kb import PIPELINE_VERSION, explorer
from kb.admin import AdminContext, BusyError, JobKind, JobRunner, admin_enabled, token_matches
from kb.config import SOURCE_DB_SCHEMA
from kb.embed import Embedder
from kb.models import Role
from kb.search import CONFIGS, SearchError, result_to_dict, search
from kb.store import latest_run
from kb.tagging import Glossary

RoleQuery = Annotated[Role, Query(description="Role asking. Required; no default.")]
NOT_FOUND = "not found"  # same message for missing and forbidden items


class JobRequest(BaseModel):
    kind: JobKind
    note: str = Field(default="", max_length=200)


class SearchResponse(BaseModel):
    query: str
    role: Role
    as_of: date | None
    config: str
    count: int
    results: list[dict[str, Any]]
    excluded: dict[str, int] | None = None


def cors_origins() -> list[str]:
    """Browser origins allowed to call the API ($KB_CORS_ORIGINS, comma separated)."""
    raw = os.environ.get("KB_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def create_app(
    *,
    embedder: Embedder,
    glossary: Glossary,
    connect: Callable[[], psycopg.Connection],
    schema: str,
    data_dir: Path = Path("data"),
    evals_dir: Path = Path("evals/results"),
    queries_path: Path = Path("evals/queries.yaml"),
    admin_token: str | None = None,
    source_schema: str = SOURCE_DB_SCHEMA,
) -> FastAPI:
    """Build the app. `connect` opens a database connection per request. Admin endpoints
    work only when `admin_token` is set (at least 16 characters)."""
    app = FastAPI(title="KB Pipeline", version=PIPELINE_VERSION)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins(),
        allow_methods=["GET", "POST"],
        allow_headers=["X-Admin-Token", "Content-Type"],
    )
    jobs = JobRunner(
        AdminContext(
            data_dir=data_dir,
            evals_dir=evals_dir,
            queries_path=queries_path,
            schema=schema,
            connect=connect,
            embedder=embedder,
            source_schema=source_schema,
        )
    )
    app.state.jobs = jobs

    def require_admin(x_admin_token: Annotated[str | None, Header()] = None) -> None:
        if not admin_enabled(admin_token):
            raise HTTPException(status_code=403, detail="admin is disabled (set KB_ADMIN_TOKEN)")
        if not token_matches(admin_token, x_admin_token):
            raise HTTPException(status_code=401, detail="invalid admin token")

    def db(action: Callable[[psycopg.Connection], Any]) -> Any:
        try:
            with connect() as conn:
                return action(conn)
        except psycopg.OperationalError as error:
            raise HTTPException(status_code=503, detail="database unavailable") from error

    @app.get("/health")
    def health() -> dict[str, Any]:
        """Service status. Reports whether the database is reachable and an index exists."""
        run = db(lambda conn: latest_run(conn, schema))
        return {
            "status": "ok" if run else "empty",
            "pipeline_version": PIPELINE_VERSION,
            "index_run": run["run_id"] if run else None,
            "embedding_model": embedder.name,
        }

    @app.get("/roles")
    def roles() -> list[dict[str, Any]]:
        """Valid roles and the access labels each may see."""
        return explorer.roles_payload()

    @app.get("/configs")
    def configs() -> list[str]:
        """Search configuration names."""
        return list(CONFIGS)

    @app.get("/search", response_model=SearchResponse)
    def search_endpoint(
        q: Annotated[str, Query(description="Question or keywords.")],
        role: RoleQuery,
        as_of: Annotated[date | None, Query(description="Versions in force that day.")] = None,
        config: Annotated[str, Query(description="Search configuration.")] = "default",
        explain: Annotated[
            bool, Query(description="Also count sources the version filter excluded.")
        ] = False,
    ) -> SearchResponse:
        if config not in CONFIGS:
            raise HTTPException(status_code=400, detail=f"unknown config; use {sorted(CONFIGS)}")

        def run(conn: psycopg.Connection) -> tuple[list[Any], dict[str, int] | None]:
            options = {
                "embedder": embedder,
                "glossary": glossary,
                "as_of": as_of,
                "config": CONFIGS[config],
                "schema": schema,
            }
            results = search(conn, q, role, **options)
            excluded = explorer.excluded_summary(conn, q, role, **options) if explain else None
            return results, excluded

        try:
            results, excluded = db(run)
        except SearchError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        payload = [result_to_dict(r) for r in results]
        return SearchResponse(
            query=q,
            role=role,
            as_of=as_of,
            config=config,
            count=len(payload),
            results=payload,
            excluded=excluded,
        )

    @app.get("/chunks/{chunk_id}/trace")
    def trace(chunk_id: str, role: RoleQuery) -> dict[str, Any]:
        """Lineage of a chunk. A chunk the role may not see is reported as not found."""
        payload = db(lambda conn: explorer.trace_payload(conn, chunk_id, role, schema))
        if payload is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        return payload

    @app.get("/ingestion/runs")
    def ingestion_runs(role: RoleQuery) -> list[dict[str, Any]]:
        """Ingestion and refresh runs, newest first; counts include only visible items."""
        return db(lambda conn: explorer.runs_for_role(conn, role, schema))

    @app.get("/ingestion/runs/{run_id}")
    def ingestion_run(run_id: str, role: RoleQuery) -> dict[str, Any]:
        """One run with the dropped and fixed items the role may see."""
        payload = db(lambda conn: explorer.run_detail_for_role(conn, run_id, role, schema))
        if payload is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        return payload

    @app.get("/ingestion/sources")
    def ingestion_sources(role: RoleQuery) -> list[dict[str, Any]]:
        """Current state of every source the role may see (indexed, changed, stale)."""
        return db(lambda conn: explorer.sources_for_role(conn, data_dir, role, schema))

    @app.get("/evals")
    def evals() -> list[dict[str, Any]]:
        """Saved evaluation runs, oldest first: aggregate metrics only."""
        return explorer.list_eval_results(evals_dir)

    @app.get("/evals/{result_id}")
    def eval_detail(result_id: str, role: RoleQuery) -> dict[str, Any]:
        """One evaluation run with per-query details limited to what the role may see."""
        payload = explorer.eval_detail_for_role(evals_dir, result_id, data_dir, role)
        if payload is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        return payload

    @app.get("/admin/status")
    def admin_status() -> dict[str, bool]:
        """Whether admin is enabled. Needs no token and reveals nothing else."""
        return {"enabled": admin_enabled(admin_token)}

    @app.post("/admin/jobs", status_code=202, dependencies=[Depends(require_admin)])
    def start_job(request: JobRequest) -> dict[str, Any]:
        """Start a background job (one at a time)."""
        try:
            return jobs.start(request.kind, request.note).to_dict()
        except BusyError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @app.get("/admin/jobs", dependencies=[Depends(require_admin)])
    def list_jobs() -> list[dict[str, Any]]:
        """Recent jobs, newest first."""
        return [job.to_dict() for job in jobs.recent()]

    @app.get("/admin/jobs/{job_id}", dependencies=[Depends(require_admin)])
    def get_job(job_id: str) -> dict[str, Any]:
        """One job with its log and result."""
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        return job.to_dict()

    return app
