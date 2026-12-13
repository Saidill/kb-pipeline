"""`kb refresh`: re-index only what changed, and report sources that may be out of date.

Change detection, per source:
- file or catalog entry changed: its fingerprint (file hash, metadata hash) differs from
  `source_state`
- result changed: the pipeline now produces different chunks for it, even though its own
  file did not change. Dedup works across sources, so editing the original SOP makes its
  copy no longer a duplicate; a glossary edit changes the normalized text of many sources.

The cheap part (load, clean, dedup, chunk, tag) runs for every source, so these cross-source
effects are always right. The expensive part (embedding) and the database writes happen only
for the sources that changed. Unchanged chunks keep their rows, embeddings, and lineage.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg

from kb.config import KB_SCHEMA, REFERENCE_DATE, SOURCE_DB_SCHEMA
from kb.embed import Embedder
from kb.ingest import current_states, embed_chunks, new_run_id
from kb.loaders import load_all
from kb.loaders.sql import load_data_dictionary
from kb.models import Chunk, LogAction, SourceMetadata, Status
from kb.pipeline import run_pipeline
from kb.sources import dataset_hash, load_sources
from kb.store import RunSummary, latest_run, source_states, stored_chunks, write_run
from kb.tagging import load_glossary


class RefreshError(ValueError):
    """Refresh cannot run; a full `kb ingest` is needed instead."""


@dataclass(frozen=True)
class RefreshResult:
    run_id: str
    file_changed: list[str]  # sources whose file or catalog entry changed (incl. new ones)
    result_changed: list[str]  # sources whose chunks changed for another reason (still indexed)
    removed: list[str]  # sources that no longer produce chunks
    unchanged: int
    chunks_written: int


def _signature(chunk: Chunk) -> tuple[str, ...]:
    """What makes a chunk 'the same': content, location, and metadata; not run or time."""
    return (
        chunk.chunk_id,
        chunk.text,
        chunk.normalized_text,
        chunk.lineage.location,
        chunk.lineage.source_hash,
        chunk.source.model_dump_json(),
    )


def _by_source(chunks: list[Chunk]) -> dict[str, list[tuple[str, ...]]]:
    grouped: dict[str, list[tuple[str, ...]]] = defaultdict(list)
    for chunk in chunks:
        grouped[chunk.source.source_id].append(_signature(chunk))
    return {source_id: sorted(signatures) for source_id, signatures in grouped.items()}


def refresh(
    data_dir: Path,
    conn: psycopg.Connection,
    embedder: Embedder,
    *,
    schema: str = KB_SCHEMA,
    source_schema: str = SOURCE_DB_SCHEMA,
) -> RefreshResult:
    """Re-index changed sources only. Requires an earlier `kb ingest` with the same model."""
    previous = latest_run(conn, schema)
    if previous is None:
        raise RefreshError("nothing indexed yet; run `kb ingest` first")
    if (previous["embedding_model"], previous["embedding_revision"]) != (
        embedder.name,
        embedder.revision,
    ):
        raise RefreshError("the embedding model changed; run a full `kb ingest`")

    started_at = datetime.now(UTC)
    run_id = new_run_id(started_at)
    documents = load_all(data_dir, conn, source_schema)
    glossary = load_glossary(data_dir / "glossary.yaml")
    result = run_pipeline(documents, glossary, run_id=run_id, ingested_at=started_at)

    old_states = source_states(conn, schema)
    old_chunks = _by_source(stored_chunks(conn, schema))
    new_chunks = _by_source(result.chunks)
    catalog = load_sources(data_dir / "sources.yaml")

    new_states = {s.source_id: s for s in current_states(data_dir, dict.fromkeys(catalog, run_id))}
    file_changed = sorted(
        source_id
        for source_id, state in new_states.items()
        if (old := old_states.get(source_id)) is None
        or (old.file_hash, old.metadata_hash) != (state.file_hash, state.metadata_hash)
    )
    result_changed = sorted(
        source_id
        for source_id in new_chunks
        if source_id not in file_changed and old_chunks.get(source_id, []) != new_chunks[source_id]
    )
    removed = sorted(set(old_chunks) - set(new_chunks))
    replace = set(file_changed) | set(result_changed) | set(removed)

    to_write = [c for c in result.chunks if c.source.source_id in replace]
    vectors = embed_chunks(embedder, to_write)

    # Each source keeps the run that last indexed it, unless it changed now.
    states = [
        state if source_id in replace or source_id not in old_states else old_states[source_id]
        for source_id, state in new_states.items()
    ]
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
        kind="refresh",
    )
    # The full log is stored: it describes the current state of every source (eval and
    # trace read it), not only what changed in this run.
    write_run(
        conn, summary, to_write, result.log, vectors, schema=schema, states=states, replace=replace
    )
    return RefreshResult(
        run_id=run_id,
        file_changed=file_changed,
        result_changed=result_changed,
        removed=removed,
        unchanged=len(catalog) - len(set(file_changed) | set(result_changed)),
        chunks_written=len(to_write),
    )


# ---------- stale report ----------


@dataclass(frozen=True)
class StaleItem:
    source_id: str
    problem: str


def stale_report(
    catalog: dict[str, SourceMetadata],
    governed_families: dict[str, str],
    on: date = REFERENCE_DATE,
) -> list[StaleItem]:
    """Sources that may be out of date or inconsistent on `on`.

    - review overdue: an active or draft source whose `review_by` has passed
    - expired but active: an active version whose `effective_to` has passed
    - should be superseded: an active version whose successor is already in force
    - broken version chain: `superseded_by` / `supersedes` pointing to the wrong place
    - referenced but not in force: a data dictionary column governed by a document family
      with no version in force
    """
    items: list[StaleItem] = []
    for meta in catalog.values():
        sid = meta.source_id
        if meta.status in (Status.ACTIVE, Status.DRAFT) and meta.review_by < on:
            items.append(StaleItem(sid, f"review overdue since {meta.review_by}"))
        if meta.status is Status.ACTIVE and meta.effective_to and meta.effective_to < on:
            items.append(StaleItem(sid, f"active but effective_to {meta.effective_to} has passed"))
        successor = catalog.get(meta.superseded_by or "")
        if meta.status is Status.ACTIVE and successor and successor.is_in_force(on):
            items.append(StaleItem(sid, f"still active, but {successor.source_id} is in force"))
        if meta.status is Status.SUPERSEDED:
            if successor is None:
                items.append(StaleItem(sid, "superseded, but superseded_by is not set"))
            elif successor.supersedes != sid:
                items.append(
                    StaleItem(
                        sid, f"superseded_by {successor.source_id}, which does not point back"
                    )
                )

    in_force_families = {m.doc_family for m in catalog.values() if m.is_in_force(on)}
    for column, family in sorted(governed_families.items()):
        if family and family not in in_force_families:
            items.append(
                StaleItem(column, f"governed by {family!r}, which has no version in force")
            )
    return sorted(items, key=lambda item: (item.source_id, item.problem))


def governed_families(data_dir: Path) -> dict[str, str]:
    """Column -> governing document family, from the data dictionary."""
    dictionary = load_data_dictionary(data_dir / "data_dictionary.yaml")
    return {column: entry.governed_by or "" for column, entry in dictionary.items()}


def format_refresh(result: RefreshResult, stale: list[StaleItem]) -> str:
    """Refresh summary followed by the stale report."""

    def names(ids: list[str]) -> str:
        return ", ".join(ids) if ids else "none"

    lines = [
        f"Refresh run {result.run_id}",
        f"  changed (file or catalog entry): {names(result.file_changed)}",
        f"  changed (pipeline result only):  {names(result.result_changed)}",
        f"  removed from the index:          {names(result.removed)}",
        f"  unchanged sources: {result.unchanged}   chunks written: {result.chunks_written}",
        "",
        f"Stale report ({len(stale)}):",
        *(f"  {item.source_id:<30} {item.problem}" for item in stale),
    ]
    if not stale:
        lines.append("  nothing is out of date")
    return "\n".join(lines)
