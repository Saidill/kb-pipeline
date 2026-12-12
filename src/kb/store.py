"""Postgres storage for chunks, ingestion runs, and the ingestion log.

Chunk metadata is stored as plain columns (not JSON) so access, status, and date filters
can be written in SQL and enforced before any ranking. Embeddings and the full-text
column are added by the search step.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from kb.access import allowed_access
from kb.config import KB_SCHEMA, REFERENCE_DATE
from kb.models import Chunk, Lineage, LogEntry, Role, SourceMetadata

SOURCE_COLUMNS = [
    "source_id", "file_path", "owner", "team", "access", "trust", "doc_family", "version",
    "status", "effective_from", "effective_to", "supersedes", "superseded_by", "last_updated",
    "review_by", "valid_until",
]  # fmt: skip
LINEAGE_COLUMNS = [
    "location", "source_hash", "ingested_at", "ingestion_run_id", "pipeline_version",
]  # fmt: skip
CHUNK_COLUMNS = ["chunk_id", "text", "normalized_text", *SOURCE_COLUMNS, *LINEAGE_COLUMNS]
LOG_COLUMNS = [
    "action", "reason", "source_id", "file_path", "location", "access", "detail",
    "duplicate_of_source", "duplicate_of_location",
]  # fmt: skip

SCHEMA_SQL = """
CREATE SCHEMA IF NOT EXISTS {schema};

CREATE TABLE IF NOT EXISTS {schema}.ingestion_runs (
    run_id           TEXT PRIMARY KEY,
    started_at       TIMESTAMPTZ NOT NULL,
    finished_at      TIMESTAMPTZ NOT NULL,
    pipeline_version TEXT NOT NULL,
    reference_date   DATE NOT NULL,
    documents_in     INTEGER NOT NULL,
    chunks_out       INTEGER NOT NULL,
    dropped          INTEGER NOT NULL,
    fixed            INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS {schema}.chunks (
    chunk_id         TEXT PRIMARY KEY,
    text             TEXT NOT NULL,
    normalized_text  TEXT NOT NULL,
    source_id        TEXT NOT NULL,
    file_path        TEXT NOT NULL,
    owner            TEXT NOT NULL,
    team             TEXT NOT NULL,
    access           TEXT NOT NULL,
    trust            SMALLINT NOT NULL,
    doc_family       TEXT NOT NULL,
    version          TEXT NOT NULL,
    status           TEXT NOT NULL,
    effective_from   DATE NOT NULL,
    effective_to     DATE,
    supersedes       TEXT,
    superseded_by    TEXT,
    last_updated     DATE NOT NULL,
    review_by        DATE NOT NULL,
    valid_until      DATE,
    location         TEXT NOT NULL,
    source_hash      TEXT NOT NULL,
    ingested_at      TIMESTAMPTZ NOT NULL,
    ingestion_run_id TEXT NOT NULL REFERENCES {schema}.ingestion_runs (run_id),
    pipeline_version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_access_idx ON {schema}.chunks (access);

CREATE TABLE IF NOT EXISTS {schema}.ingestion_log (
    id                    BIGSERIAL PRIMARY KEY,
    run_id                TEXT NOT NULL REFERENCES {schema}.ingestion_runs (run_id),
    action                TEXT NOT NULL,
    reason                TEXT NOT NULL,
    source_id             TEXT NOT NULL,
    file_path             TEXT NOT NULL,
    location              TEXT NOT NULL,
    access                TEXT NOT NULL,
    detail                TEXT NOT NULL,
    duplicate_of_source   TEXT,
    duplicate_of_location TEXT
);
"""


@dataclass(frozen=True)
class RunSummary:
    run_id: str
    started_at: datetime
    finished_at: datetime
    documents_in: int
    chunks_out: int
    dropped: int
    fixed: int


def _ident(*names: str) -> sql.Identifier:
    return sql.Identifier(*names)


def init_schema(conn: psycopg.Connection, schema: str = KB_SCHEMA) -> None:
    """Create the knowledge base tables if they do not exist."""
    conn.execute(sql.SQL(SCHEMA_SQL).format(schema=_ident(schema)))


def _chunk_row(chunk: Chunk) -> dict[str, Any]:
    row: dict[str, Any] = {
        "chunk_id": chunk.chunk_id,
        "text": chunk.text,
        "normalized_text": chunk.normalized_text,
    }
    row |= chunk.source.model_dump(mode="python")
    row |= chunk.lineage.model_dump(include=set(LINEAGE_COLUMNS), mode="python")
    row["trust"] = int(chunk.source.trust)
    return row


def _insert(conn: psycopg.Connection, schema: str, table: str, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    columns = list(rows[0])
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        _ident(schema, table),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
        sql.SQL(", ").join(sql.Placeholder(c) for c in columns),
    )
    with conn.cursor() as cur:
        cur.executemany(query, rows)


def save_run(
    conn: psycopg.Connection,
    summary: RunSummary,
    chunks: list[Chunk],
    log: list[LogEntry],
    schema: str = KB_SCHEMA,
) -> None:
    """Replace all chunks with this run's chunks and append the run and its log, atomically.

    Every run is a full rebuild for now; incremental refresh comes later. Runs and log
    entries are kept, so earlier runs stay traceable.
    """
    with conn.transaction():
        init_schema(conn, schema)
        run_row = {
            "run_id": summary.run_id,
            "started_at": summary.started_at,
            "finished_at": summary.finished_at,
            "pipeline_version": chunks[0].lineage.pipeline_version if chunks else "",
            "reference_date": REFERENCE_DATE,
            "documents_in": summary.documents_in,
            "chunks_out": summary.chunks_out,
            "dropped": summary.dropped,
            "fixed": summary.fixed,
        }
        _insert(conn, schema, "ingestion_runs", [run_row])
        conn.execute(sql.SQL("DELETE FROM {}").format(_ident(schema, "chunks")))
        _insert(conn, schema, "chunks", [_chunk_row(c) for c in chunks])
        log_rows = [
            {"run_id": summary.run_id, **entry.model_dump(include=set(LOG_COLUMNS), mode="python")}
            for entry in log
        ]
        _insert(conn, schema, "ingestion_log", log_rows)


def _chunk_from_row(row: dict[str, Any]) -> Chunk:
    source = SourceMetadata(**{c: row[c] for c in SOURCE_COLUMNS})
    lineage = Lineage(
        chunk_id=row["chunk_id"],
        source_id=row["source_id"],
        file_path=row["file_path"],
        **{c: row[c] for c in LINEAGE_COLUMNS},
    )
    return Chunk(
        text=row["text"], normalized_text=row["normalized_text"], source=source, lineage=lineage
    )


def get_chunk(
    conn: psycopg.Connection, chunk_id: str, role: Role | str, schema: str = KB_SCHEMA
) -> Chunk | None:
    """Fetch a chunk if the role may see it. A forbidden chunk looks exactly like a missing
    one (None), so callers cannot learn that a restricted chunk exists."""
    query = sql.SQL("SELECT * FROM {} WHERE chunk_id = %s AND access = ANY(%s)").format(
        _ident(schema, "chunks")
    )
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(query, (chunk_id, allowed_access(role))).fetchone()
    return _chunk_from_row(row) if row else None


def get_source_log(
    conn: psycopg.Connection, run_id: str, source_id: str, role: Role | str, schema: str = KB_SCHEMA
) -> list[dict[str, Any]]:
    """Log entries of one run that concern a source: its own fixes and drops, plus copies
    that were dropped in its favour. Filtered by the role's access in SQL."""
    query = sql.SQL(
        "SELECT action, reason, source_id, location, detail, duplicate_of_source, "
        "duplicate_of_location FROM {} "
        "WHERE run_id = %s AND (source_id = %s OR duplicate_of_source = %s) "
        "AND access = ANY(%s) ORDER BY id"
    ).format(_ident(schema, "ingestion_log"))
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, (run_id, source_id, source_id, allowed_access(role))).fetchall()
