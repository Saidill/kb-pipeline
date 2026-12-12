"""The ingestion pipeline as one pure function: Documents in, Chunks and a log out.

load (done by the caller) -> normalize -> drop duplicate documents -> drop duplicate rows
-> drop expired -> chunk -> tag. No database access here, so the whole pipeline can be
tested on generated data without Postgres.
"""

from dataclasses import dataclass
from datetime import date, datetime

from kb.chunk import chunk_documents
from kb.clean import (
    drop_duplicate_documents,
    drop_duplicate_rows,
    drop_expired,
    normalize_documents,
)
from kb.config import NEAR_DUP_THRESHOLD, REFERENCE_DATE
from kb.models import Chunk, Document, LogEntry
from kb.tagging import Glossary, build_chunks


@dataclass(frozen=True)
class PipelineResult:
    chunks: list[Chunk]
    log: list[LogEntry]
    documents_in: int


def run_pipeline(
    documents: list[Document],
    glossary: Glossary,
    *,
    run_id: str,
    ingested_at: datetime,
    reference_date: date = REFERENCE_DATE,
    near_dup_threshold: float = NEAR_DUP_THRESHOLD,
) -> PipelineResult:
    """Clean, deduplicate, drop expired records, chunk, and tag."""
    log: list[LogEntry] = []

    step = normalize_documents(documents)
    log += step.log
    step = drop_duplicate_documents(step.documents, near_dup_threshold)
    log += step.log
    step = drop_duplicate_rows(step.documents)
    log += step.log
    step = drop_expired(step.documents, reference_date)
    log += step.log

    drafts = chunk_documents(step.documents)
    chunks = build_chunks(drafts, glossary, run_id=run_id, ingested_at=ingested_at)
    return PipelineResult(chunks=chunks, log=log, documents_in=len(documents))
