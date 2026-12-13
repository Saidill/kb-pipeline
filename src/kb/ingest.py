"""`kb ingest` and `kb trace`: run the pipeline against Postgres and explain the result."""

import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from kb.embed import Embedder
from kb.loaders import load_all
from kb.models import Chunk, LogAction, LogEntry
from kb.pipeline import PipelineResult, run_pipeline
from kb.sources import dataset_hash
from kb.store import ChunkVectors, RunSummary, save_run
from kb.tagging import load_glossary


def new_run_id(started_at: datetime) -> str:
    """Readable and unique: 'run-20261212T160000Z-1a2b3c'."""
    return f"run-{started_at:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"


def ingest(
    data_dir: Path, conn: psycopg.Connection, embedder: Embedder
) -> tuple[RunSummary, PipelineResult]:
    """Load every source, run the pipeline, embed the chunks, and store everything."""
    started_at = datetime.now(UTC)
    run_id = new_run_id(started_at)
    documents = load_all(data_dir, conn)
    glossary = load_glossary(data_dir / "glossary.yaml")
    result = run_pipeline(documents, glossary, run_id=run_id, ingested_at=started_at)

    normalized = embedder.embed_passages([c.normalized_text for c in result.chunks])
    raw = embedder.embed_passages([c.text for c in result.chunks])
    vectors = [ChunkVectors(n, r) for n, r in zip(normalized, raw, strict=True)]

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
    save_run(conn, summary, result.chunks, result.log, vectors)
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
