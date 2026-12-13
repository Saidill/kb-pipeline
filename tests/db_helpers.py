"""Helpers for tests that write to Postgres in a throwaway schema."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import psycopg

from kb.embed import FakeEmbedder
from kb.models import Chunk, Lineage, LogEntry, SourceMetadata
from kb.store import ChunkVectors, RunSummary, save_run
from tests.conftest import SAMPLE_HASH

RUN_AT = datetime(2026, 12, 1, tzinfo=UTC)


@contextmanager
def temp_schema(conn: psycopg.Connection, name: str) -> Iterator[str]:
    """Yield a schema name and drop the schema afterwards, whatever happens."""
    conn.execute(f"DROP SCHEMA IF EXISTS {name} CASCADE")
    conn.commit()
    try:
        yield name
    finally:
        conn.rollback()
        conn.execute(f"DROP SCHEMA IF EXISTS {name} CASCADE")
        conn.commit()


def make_chunk(
    meta: SourceMetadata,
    number: int,
    text: str,
    run_id: str = "run-test",
    normalized_text: str | None = None,
) -> Chunk:
    chunk_id = f"{meta.source_id}#{number:03d}"
    return Chunk(
        text=text,
        normalized_text=normalized_text or text,
        source=meta,
        lineage=Lineage(
            chunk_id=chunk_id,
            source_id=meta.source_id,
            file_path=meta.file_path,
            location=f"page {number}",
            source_hash=SAMPLE_HASH,
            ingested_at=RUN_AT,
            ingestion_run_id=run_id,
            pipeline_version="0.1.0",
        ),
    )


def summary(run_id: str = "run-test", chunks: int = 0) -> RunSummary:
    return RunSummary(
        run_id, RUN_AT, RUN_AT, documents_in=chunks, chunks_out=chunks, dropped=0, fixed=0
    )


def index_chunks(
    conn: psycopg.Connection,
    schema: str,
    chunks: list[Chunk],
    run_id: str = "run-test",
    log: list[LogEntry] | None = None,
    dataset_hash: str = "",
) -> FakeEmbedder:
    """Store chunks with fake-embedder vectors, as `kb ingest` would. Returns the embedder."""
    embedder = FakeEmbedder()
    vectors = [
        ChunkVectors(n, r)
        for n, r in zip(
            embedder.embed_passages([c.normalized_text for c in chunks]),
            embedder.embed_passages([c.text for c in chunks]),
            strict=True,
        )
    ]
    run = RunSummary(
        run_id,
        RUN_AT,
        RUN_AT,
        len(chunks),
        len(chunks),
        0,
        0,
        embedder.name,
        embedder.revision,
        dataset_hash,
    )
    save_run(conn, run, chunks, log or [], vectors, schema=schema)
    return embedder
