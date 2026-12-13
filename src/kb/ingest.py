"""`kb ingest` and `kb trace`: run the pipeline against Postgres and explain the result."""

import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from kb.config import KB_SCHEMA, SOURCE_DB_SCHEMA
from kb.embed import Embedder
from kb.loaders import load_all
from kb.models import Chunk, LogAction, LogEntry
from kb.pipeline import PipelineResult, run_pipeline
from kb.sources import dataset_hash, load_sources, source_fingerprint
from kb.store import ChunkVectors, RunSummary, SourceState, save_run
from kb.tagging import load_glossary


def new_run_id(started_at: datetime) -> str:
    """Readable and unique: 'run-20261212T160000Z-1a2b3c'."""
    return f"run-{started_at:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"


def embed_chunks(embedder: Embedder, chunks: list[Chunk]) -> list[ChunkVectors]:
    """Both embeddings of every chunk: alias-resolved text and original text."""
    normalized = embedder.embed_passages([c.normalized_text for c in chunks])
    raw = embedder.embed_passages([c.text for c in chunks])
    return [ChunkVectors(n, r) for n, r in zip(normalized, raw, strict=True)]


def current_states(data_dir: Path, run_ids: dict[str, str]) -> list[SourceState]:
    """Fingerprint of every catalog source; `run_ids` says which run last indexed each."""
    states = []
    for source_id, meta in load_sources(data_dir / "sources.yaml").items():
        file_hash, metadata_hash = source_fingerprint(data_dir / "raw", meta)
        states.append(
            SourceState(source_id, meta.file_path, file_hash, metadata_hash, run_ids[source_id])
        )
    return states


def ingest(
    data_dir: Path,
    conn: psycopg.Connection,
    embedder: Embedder,
    *,
    schema: str = KB_SCHEMA,
    source_schema: str = SOURCE_DB_SCHEMA,
) -> tuple[RunSummary, PipelineResult]:
    """Full rebuild: load every source, run the pipeline, embed, and store everything."""
    started_at = datetime.now(UTC)
    run_id = new_run_id(started_at)
    documents = load_all(data_dir, conn, source_schema)
    glossary = load_glossary(data_dir / "glossary.yaml")
    result = run_pipeline(documents, glossary, run_id=run_id, ingested_at=started_at)
    vectors = embed_chunks(embedder, result.chunks)

    actions = Counter(entry.action for entry in result.log)
    summary = RunSummary(
        run_id=run_id,
        started_at=started_at,
        finished_at=datetime.now(UTC),
        documents_in=result.documents_in,
        chunks_out=len(result.chunks),
        dropped=actions[LogAction.DROPPED],
        fixed=actions[LogAction.FIXED],
        embedding_model=embedder.name,
        embedding_revision=embedder.revision,
        dataset_hash=dataset_hash(data_dir),
    )
    catalog_ids = load_sources(data_dir / "sources.yaml")
    states = current_states(data_dir, dict.fromkeys(catalog_ids, run_id))
    save_run(conn, summary, result.chunks, result.log, vectors, schema=schema, states=states)
    return summary, result


def _log_line(entry: LogEntry) -> str:
    line = f"  {entry.reason.value:<20} {entry.source_id}  [{entry.location}]  {entry.detail}"
    if entry.duplicate_of_source:
        line += f"  (kept: {entry.duplicate_of_source} [{entry.duplicate_of_location}])"
    return line


def format_report(summary: RunSummary, result: PipelineResult) -> str:
    """Ingestion report: what was loaded, stored, dropped, and fixed, and why."""
    per_source = Counter(chunk.source.source_id for chunk in result.chunks)
    dropped = [e for e in result.log if e.action is LogAction.DROPPED]
    fixed = [e for e in result.log if e.action is LogAction.FIXED]
    lines = [
        f"Ingestion run {summary.run_id}",
        f"Embedding model: {summary.embedding_model}@{summary.embedding_revision}",
        f"Documents loaded: {summary.documents_in}   Chunks stored: {summary.chunks_out}   "
        f"Dropped: {summary.dropped}   Fixed: {summary.fixed}",
        "",
        "Chunks per source:",
        *(f"  {source_id:<30} {count}" for source_id, count in per_source.items()),
        "",
        f"Dropped ({len(dropped)}):",
        *(_log_line(e) for e in dropped),
        "",
        f"Fixed ({len(fixed)}):",
        *(_log_line(e) for e in fixed),
    ]
    return "\n".join(lines)


def format_trace(chunk: Chunk, source_log: list[dict[str, Any]]) -> str:
    """Full lineage and metadata of one chunk, plus what the pipeline did to its source."""
    meta, lineage = chunk.source, chunk.lineage
    lines = [
        f"Chunk {lineage.chunk_id}",
        "",
        "Lineage",
        f"  source_id         {lineage.source_id}",
        f"  file_path         {lineage.file_path}",
        f"  location          {lineage.location}",
        f"  source_hash       {lineage.source_hash}",
        f"  ingested_at       {lineage.ingested_at.isoformat()}",
        f"  ingestion_run_id  {lineage.ingestion_run_id}",
        f"  pipeline_version  {lineage.pipeline_version}",
        "",
        "Ownership",
        f"  owner {meta.owner} | team {meta.team} | access {meta.access} | trust {int(meta.trust)}",
        "",
        "Version",
        f"  family {meta.doc_family} | version {meta.version} | status {meta.status}",
        f"  effective {meta.effective_from} to {meta.effective_to or 'open'}",
        f"  supersedes {meta.supersedes or '-'} | superseded_by {meta.superseded_by or '-'}",
        f"  last_updated {meta.last_updated} | review_by {meta.review_by} | "
        f"valid_until {meta.valid_until or '-'}",
        "",
        f"Pipeline actions on this source ({len(source_log)})",
    ]
    for row in source_log:
        kept = ""
        if row["duplicate_of_source"]:
            kept = f" -> kept {row['duplicate_of_source']} [{row['duplicate_of_location']}]"
        lines.append(f"  {row['action']}/{row['reason']} [{row['location']}] {row['detail']}{kept}")
    lines += ["", "Text", *(f"  {line}" for line in chunk.text.splitlines())]
    return "\n".join(lines)
