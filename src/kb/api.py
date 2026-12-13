"""FastAPI search endpoint. A thin layer over `search()`: no ranking or access logic here.

The role is a query parameter because the MVP has no authentication. In a real deployment
it must come from the identity provider (SSO), never from the client.
"""

from collections.abc import Callable
from datetime import date
from typing import Annotated, Any

import psycopg
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from kb import PIPELINE_VERSION
from kb.embed import Embedder
from kb.models import Role
from kb.search import CONFIGS, SearchError, result_to_dict, search
from kb.store import latest_run
from kb.tagging import Glossary


class SearchResponse(BaseModel):
    query: str
    role: Role
    as_of: date | None
    count: int
    results: list[dict[str, Any]]


def create_app(
    *,
    embedder: Embedder,
    glossary: Glossary,
    connect: Callable[[], psycopg.Connection],
    schema: str,
) -> FastAPI:
    """Build the app. `connect` opens a database connection per request."""
    app = FastAPI(title="KB Pipeline", version=PIPELINE_VERSION)

    @app.get("/health")
    def health() -> dict[str, Any]:
        """Service status. Reports whether the database is reachable and an index exists."""
        try:
            with connect() as conn:
                run = latest_run(conn, schema)
        except psycopg.OperationalError as error:
            raise HTTPException(status_code=503, detail="database unavailable") from error
        return {
            "status": "ok" if run else "empty",
            "pipeline_version": PIPELINE_VERSION,
            "index_run": run["run_id"] if run else None,
            "embedding_model": embedder.name,
        }

    @app.get("/search", response_model=SearchResponse)
    def search_endpoint(
        q: Annotated[str, Query(description="Question or keywords.")],
        role: Annotated[Role, Query(description="Role asking. Required; no default.")],
        as_of: Annotated[date | None, Query(description="Versions in force that day.")] = None,
        config: Annotated[str, Query(description="Search configuration.")] = "default",
    ) -> SearchResponse:
        if config not in CONFIGS:
            raise HTTPException(status_code=400, detail=f"unknown config; use {sorted(CONFIGS)}")
        try:
            with connect() as conn:
                results = search(
                    conn,
                    q,
                    role,
                    embedder=embedder,
                    glossary=glossary,
                    as_of=as_of,
                    config=CONFIGS[config],
                    schema=schema,
                )
        except SearchError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        payload = [result_to_dict(r) for r in results]
        return SearchResponse(query=q, role=role, as_of=as_of, count=len(payload), results=payload)

    return app
