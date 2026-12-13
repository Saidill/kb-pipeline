"""Postgres storage for chunks, ingestion runs, and the ingestion log.

Chunk metadata is stored as plain columns (not JSON) so access, status, and date filters
can be written in SQL and enforced before any ranking.

Each chunk has two embeddings and two full-text columns: one for `normalized_text` (aliases
resolved) and one for the original `text`. Search uses the normalized pair by default; the
raw pair exists so evaluation can measure what alias resolution adds.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from kb import PIPELINE_VERSION
from kb.access import allowed_access
from kb.config import EMBEDDING_DIM, KB_SCHEMA, REFERENCE_DATE, TEXT_SEARCH_CONFIG
from kb.embed import to_pgvector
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
CREATE EXTENSION IF NOT EXISTS vector;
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

ALTER TABLE {schema}.ingestion_runs
    ADD COLUMN IF NOT EXISTS embedding_model TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS embedding_revision TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS dataset_hash TEXT NOT NULL DEFAULT '';

ALTER TABLE {schema}.chunks
    ADD COLUMN IF NOT EXISTS embedding vector({dim}),
    ADD COLUMN IF NOT EXISTS embedding_raw vector({dim}),
    ADD COLUMN IF NOT EXISTS tsv tsvector
        GENERATED ALWAYS AS (to_tsvector({ts_config}, normalized_text)) STORED,
    ADD COLUMN IF NOT EXISTS tsv_raw tsvector
        GENERATED ALWAYS AS (to_tsvector({ts_config}, text)) STORED;
CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON {schema}.chunks USING gin (tsv);

ALTER TABLE {schema}.ingestion_runs
    ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'ingest';

CREATE TABLE IF NOT EXISTS {schema}.source_state (
    source_id     TEXT PRIMARY KEY,
    file_path     TEXT NOT NULL,
    file_hash     TEXT NOT NULL,
    metadata_hash TEXT NOT NULL,
    run_id        TEXT NOT NULL REFERENCES {schema}.ingestion_runs (run_id)
);
CREATE INDEX IF NOT EXISTS chunks_tsv_raw_idx ON {schema}.chunks USING gin (tsv_raw);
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
    embedding_model: str = ""
    embedding_revision: str = ""
    dataset_hash: str = ""
    kind: str = "ingest"  # "ingest" (full rebuild) or "refresh" (changed sources only)


@dataclass(frozen=True)
class SourceState:
    """Fingerprint of one source when it was last (re)indexed."""

    source_id: str
    file_path: str
    file_hash: str
    metadata_hash: str
    run_id: str


@dataclass(frozen=True)
class ChunkVectors:
    """Embeddings of one chunk: of `normalized_text` and of the original `text`."""

    normalized: list[float]
    raw: list[float]


def _ident(*names: str) -> sql.Identifier:
    return sql.Identifier(*names)


def init_schema(conn: psycopg.Connection, schema: str = KB_SCHEMA) -> None:
    """Create the knowledge base tables if they do not exist."""
    conn.execute(
        sql.SQL(SCHEMA_SQL).format(
            schema=_ident(schema),
            dim=sql.Literal(EMBEDDING_DIM),
            ts_config=sql.Literal(TEXT_SEARCH_CONFIG),
        )
    )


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
    vectors: list[ChunkVectors] | None = None,
    schema: str = KB_SCHEMA,
    states: list[SourceState] | None = None,
) -> None:
    """Full rebuild: replace every chunk with this run's chunks (see `write_run`)."""
    write_run(conn, summary, chunks, log, vectors, schema=schema, states=states, replace=None)


def write_run(
    conn: psycopg.Connection,
    summary: RunSummary,
    chunks: list[Chunk],
    log: list[LogEntry],
    vectors: list[ChunkVectors] | None = None,
    *,
    schema: str = KB_SCHEMA,
    states: list[SourceState] | None = None,
    replace: set[str] | None = None,
) -> None:
    """Record a run and write its chunks, atomically.

    `replace=None` deletes every chunk first (full rebuild). Otherwise only chunks of the
    listed source ids are deleted, and `chunks` must belong to those sources: every other
    source keeps its chunks and embeddings untouched. When `states` is given it becomes the
    full content of `source_state`. Runs and log entries are always appended, never deleted.
    """
    if vectors is not None and len(vectors) != len(chunks):
        raise ValueError("one ChunkVectors per chunk is required")
    if replace is not None and any(c.source.source_id not in replace for c in chunks):
        raise ValueError("chunks must belong to the replaced sources")
    with conn.transaction():
        init_schema(conn, schema)
        run_row = {
            "run_id": summary.run_id,
            "started_at": summary.started_at,
            "finished_at": summary.finished_at,
            "pipeline_version": PIPELINE_VERSION,
            "reference_date": REFERENCE_DATE,
            "documents_in": summary.documents_in,
            "chunks_out": summary.chunks_out,
            "dropped": summary.dropped,
            "fixed": summary.fixed,
            "embedding_model": summary.embedding_model,
            "embedding_revision": summary.embedding_revision,
            "dataset_hash": summary.dataset_hash,
            "kind": summary.kind,
        }
        _insert(conn, schema, "ingestion_runs", [run_row])
        chunks_table = _ident(schema, "chunks")
        if replace is None:
            conn.execute(sql.SQL("DELETE FROM {}").format(chunks_table))
        elif replace:
            conn.execute(
                sql.SQL("DELETE FROM {} WHERE source_id = ANY(%s)").format(chunks_table),
                (sorted(replace),),
            )
        rows = [_chunk_row(c) for c in chunks]
        if vectors is not None:
            for row, vector in zip(rows, vectors, strict=True):
                row["embedding"] = to_pgvector(vector.normalized)
                row["embedding_raw"] = to_pgvector(vector.raw)
        _insert(conn, schema, "chunks", rows)
        log_rows = [
            {"run_id": summary.run_id, **entry.model_dump(include=set(LOG_COLUMNS), mode="python")}
            for entry in log
        ]
        _insert(conn, schema, "ingestion_log", log_rows)
        if states is not None:
            conn.execute(sql.SQL("DELETE FROM {}").format(_ident(schema, "source_state")))
            _insert(conn, schema, "source_state", [vars(state) for state in states])


def source_states(conn: psycopg.Connection, schema: str = KB_SCHEMA) -> dict[str, SourceState]:
    """Stored fingerprints keyed by source id (empty before the first ingest)."""
    init_schema(conn, schema)
    query = sql.SQL("SELECT * FROM {}").format(_ident(schema, "source_state"))
    with conn.cursor(row_factory=dict_row) as cur:
        return {row["source_id"]: SourceState(**row) for row in cur.execute(query)}


def stored_chunks(conn: psycopg.Connection, schema: str = KB_SCHEMA) -> list[Chunk]:
    """Every indexed chunk without embeddings, ordered by chunk id (operator view)."""
    query = sql.SQL("SELECT {} FROM {} ORDER BY chunk_id").format(
        sql.SQL(", ").join(map(sql.Identifier, CHUNK_COLUMNS)), _ident(schema, "chunks")
    )
    with conn.cursor(row_factory=dict_row) as cur:
        return [chunk_from_row(row) for row in cur.execute(query)]


def latest_run(conn: psycopg.Connection, schema: str = KB_SCHEMA) -> dict[str, Any] | None:
    """The most recent ingestion run, or None if nothing was ingested yet."""
    exists = conn.execute("SELECT to_regclass(%s)", (f"{schema}.ingestion_runs",)).fetchone()
    if exists is None or exists[0] is None:
        return None
    query = sql.SQL("SELECT * FROM {} ORDER BY started_at DESC, run_id DESC LIMIT 1").format(
        _ident(schema, "ingestion_runs")
    )
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query).fetchone()


def chunk_from_row(row: dict[str, Any]) -> Chunk:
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
    query = sql.SQL("SELECT {} FROM {} WHERE chunk_id = %s AND access = ANY(%s)").format(
        sql.SQL(", ").join(map(sql.Identifier, CHUNK_COLUMNS)), _ident(schema, "chunks")
    )
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(query, (chunk_id, allowed_access(role))).fetchone()
    return chunk_from_row(row) if row else None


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


def run_log(conn: psycopg.Connection, run_id: str, schema: str = KB_SCHEMA) -> list[dict[str, Any]]:
    """All ingestion log entries of a run, in order. For evaluation (not role-filtered:
    it is an operator view, never exposed through search interfaces)."""
    query = sql.SQL("SELECT * FROM {} WHERE run_id = %s ORDER BY id").format(
        _ident(schema, "ingestion_log")
    )
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, (run_id,)).fetchall()
