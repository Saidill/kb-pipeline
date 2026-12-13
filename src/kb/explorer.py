"""Read-only views for the Retrieval Explorer web UI.

Every view takes a role and shows only what that role may see: sources, log entries, chunk
counts, and evaluation details are filtered by access label, and counts are computed from
the filtered items, so a role cannot learn that a restricted document exists.
"""

import json
import re
from collections import Counter
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from kb.access import allowed_access
from kb.config import KB_SCHEMA, REFERENCE_DATE, ROLE_ACCESS
from kb.embed import Embedder
from kb.evaluate import EvalRun
from kb.models import Role, SourceMetadata
from kb.refresh import governed_families, stale_report
from kb.search import SearchConfig, search
from kb.sources import load_sources, source_fingerprint
from kb.store import get_chunk, get_source_log, source_states
from kb.tagging import Glossary

RESULT_ID = re.compile(r"^[0-9]{8}T[0-9]{6}Z_[a-z_]+(_[0-9]+)?$")


def roles_payload() -> list[dict[str, Any]]:
    """Valid roles and what each may see, for the role dropdown."""
    return [{"role": r.value, "access": sorted(ROLE_ACCESS[r.value])} for r in Role]


def _visible_catalog(data_dir: Path, role: Role | str) -> dict[str, SourceMetadata]:
    allowed = set(allowed_access(role))
    catalog = load_sources(data_dir / "sources.yaml")
    return {sid: m for sid, m in catalog.items() if m.access.value in allowed}


# ---------- search: what the version filter excluded ----------


def excluded_summary(
    conn: psycopg.Connection,
    query: str,
    role: Role | str,
    *,
    embedder: Embedder,
    glossary: Glossary,
    as_of: date | None,
    config: SearchConfig,
    schema: str,
) -> dict[str, int]:
    """Sources among the role's own candidates that the version filter removed, by reason
    (e.g. {"superseded": 1, "draft": 1}). Runs the same search with the version filter off,
    so it only ever looks at chunks the role may see."""
    if not config.versions:
        return {}
    unfiltered = search(
        conn,
        query,
        role,
        embedder=embedder,
        glossary=glossary,
        as_of=as_of,
        config=replace(config, name="explain", versions=False, top_k=config.candidates),
        schema=schema,
    )
    on = as_of or REFERENCE_DATE
    reasons: dict[str, set[str]] = {}
    for result in unfiltered:
        meta = result.chunk.source
        in_force = meta.is_in_force(on) and (as_of is not None or meta.status.value == "active")
        if in_force:
            continue
        if meta.status.value == "draft":
            reason = "draft"
        elif meta.status.value in ("superseded", "archived"):
            reason = "superseded"
        else:
            reason = "not_in_force"
        reasons.setdefault(reason, set()).add(meta.source_id)
    return {reason: len(sources) for reason, sources in sorted(reasons.items())}


# ---------- trace ----------


def trace_payload(
    conn: psycopg.Connection, chunk_id: str, role: Role | str, schema: str = KB_SCHEMA
) -> dict[str, Any] | None:
    """Lineage and pipeline actions of a chunk, or None if missing or not allowed."""
    chunk = get_chunk(conn, chunk_id, role, schema)
    if chunk is None:
        return None
    lineage, meta = chunk.lineage, chunk.source
    actions = get_source_log(conn, lineage.ingestion_run_id, meta.source_id, role, schema)
    return {
        "chunk_id": chunk.chunk_id,
        "text": chunk.text,
        "normalized_text": chunk.normalized_text,
        "lineage": lineage.model_dump(mode="json"),
        "source": meta.model_dump(mode="json"),
        "actions": actions,
    }


# ---------- ingestion ----------


def runs_for_role(
    conn: psycopg.Connection, role: Role | str, schema: str = KB_SCHEMA
) -> list[dict[str, Any]]:
    """Every run, newest first, with dropped/fixed counts limited to visible items."""
    query = sql.SQL(
        """
        SELECT r.run_id, r.kind, r.started_at, r.finished_at, r.embedding_model,
               r.dataset_hash,
               count(l.id) FILTER (WHERE l.action = 'dropped') AS dropped,
               count(l.id) FILTER (WHERE l.action = 'fixed') AS fixed
        FROM {runs} r
        LEFT JOIN {log} l ON l.run_id = r.run_id AND l.access = ANY(%s)
        GROUP BY r.run_id
        ORDER BY r.started_at DESC, r.run_id DESC
        """
    ).format(
        runs=sql.Identifier(schema, "ingestion_runs"), log=sql.Identifier(schema, "ingestion_log")
    )
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, (allowed_access(role),)).fetchall()


def run_detail_for_role(
    conn: psycopg.Connection, run_id: str, role: Role | str, schema: str = KB_SCHEMA
) -> dict[str, Any] | None:
    """One run with its visible log entries and counts by reason."""
    runs = {r["run_id"]: r for r in runs_for_role(conn, role, schema)}
    if run_id not in runs:
        return None
    query = sql.SQL(
        "SELECT action, reason, source_id, file_path, location, detail, duplicate_of_source, "
        "duplicate_of_location FROM {} WHERE run_id = %s AND access = ANY(%s) ORDER BY id"
    ).format(sql.Identifier(schema, "ingestion_log"))
    with conn.cursor(row_factory=dict_row) as cur:
        items = cur.execute(query, (run_id, allowed_access(role))).fetchall()
    by_reason = Counter(f"{i['action']}:{i['reason']}" for i in items)
    return {**runs[run_id], "items": items, "by_reason": dict(sorted(by_reason.items()))}


def sources_for_role(
    conn: psycopg.Connection, data_dir: Path, role: Role | str, schema: str = KB_SCHEMA
) -> list[dict[str, Any]]:
    """Current state of every visible source: indexed chunks, whether the file changed since
    it was indexed (pending refresh), whether it was dropped, and stale-report problems."""
    catalog = _visible_catalog(data_dir, role)
    states = source_states(conn, schema)
    counts_query = sql.SQL(
        "SELECT source_id, count(*) AS n FROM {} WHERE access = ANY(%s) GROUP BY source_id"
    ).format(sql.Identifier(schema, "chunks"))
    counts = {
        row[0]: row[1] for row in conn.execute(counts_query, (allowed_access(role),)).fetchall()
    }
    drops_query = sql.SQL(
        """
        SELECT l.source_id, l.reason, l.duplicate_of_source FROM {log} l
        WHERE l.location = 'whole file' AND l.action = 'dropped' AND l.access = ANY(%s)
          AND l.run_id = (SELECT run_id FROM {runs} ORDER BY started_at DESC, run_id DESC LIMIT 1)
        """
    ).format(
        log=sql.Identifier(schema, "ingestion_log"), runs=sql.Identifier(schema, "ingestion_runs")
    )
    drops = {
        row[0]: {"reason": row[1], "kept": row[2]}
        for row in conn.execute(drops_query, (allowed_access(role),)).fetchall()
    }
    stale: dict[str, list[str]] = {}
    for item in stale_report(load_sources(data_dir / "sources.yaml"), governed_families(data_dir)):
        if item.source_id in catalog:
            stale.setdefault(item.source_id, []).append(item.problem)

    rows = []
    for sid, meta in catalog.items():
        state = states.get(sid)
        file_hash, metadata_hash = source_fingerprint(data_dir / "raw", meta)
        pending = state is None or (state.file_hash, state.metadata_hash) != (
            file_hash,
            metadata_hash,
        )
        rows.append(
            {
                "source_id": sid,
                "file_path": meta.file_path,
                "access": meta.access.value,
                "owner": meta.owner,
                "team": meta.team,
                "trust": int(meta.trust),
                "status": meta.status.value,
                "version": meta.version,
                "last_updated": meta.last_updated.isoformat(),
                "review_by": meta.review_by.isoformat(),
                "chunks": counts.get(sid, 0),
                "last_indexed_run": state.run_id if state else None,
                "changed_since_index": pending,
                "dropped": drops.get(sid),
                "stale": stale.get(sid, []),
            }
        )
    return rows


# ---------- evaluation ----------


def list_eval_results(results_dir: Path) -> list[dict[str, Any]]:
    """Summary of every saved run, oldest first. Aggregate metrics only: no per-query data."""
    summaries = []
    for path in sorted(results_dir.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        summaries.append(
            {
                "id": path.stem,
                "timestamp": data["timestamp"],
                "config_name": data["config_name"],
                "git_commit": data["git_commit"],
                "note": data["note"],
                "metrics": {k: v for k, v in data["metrics"].items() if k != "hit_at_5_by_tag"},
                "hit_at_5_by_tag": data["metrics"]["hit_at_5_by_tag"],
            }
        )
    return summaries


def eval_detail_for_role(
    results_dir: Path, result_id: str, data_dir: Path, role: Role | str
) -> dict[str, Any] | None:
    """One saved run with per-query details limited to what the role may see.

    Retrieved items with a forbidden access label are removed, and so are labels and
    duplicate entries that name restricted sources. Aggregate metrics are kept: they
    describe the system, not any document.
    """
    allowed = set(allowed_access(role))
    if not RESULT_ID.match(result_id):  # also blocks path traversal
        return None
    path = results_dir / f"{result_id}.json"
    if not path.is_file():
        return None
    run = EvalRun.model_validate_json(path.read_text(encoding="utf-8"))
    catalog = load_sources(data_dir / "sources.yaml")
    visible_ids = {sid for sid, m in catalog.items() if m.access.value in allowed}
    visible_paths = {m.file_path for sid, m in catalog.items() if sid in visible_ids}

    queries = []
    for q in run.queries:
        item = q.model_dump(mode="json")
        item["retrieved"] = [r for r in item["retrieved"] if r["access"] in allowed]
        item["expected"] = [s for s in item["expected"] if s in visible_ids]
        queries.append(item)
    duplicates = {
        key: [entry for entry in entries if entry.split(" [")[0] in visible_paths]
        for key, entries in run.duplicates.items()
    }
    body = run.model_dump(mode="json", exclude={"queries", "duplicates"})
    return {"id": result_id, **body, "duplicates": duplicates, "queries": queries}
