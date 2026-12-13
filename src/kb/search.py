"""Search: the one function every interface (CLI, API, MCP, eval) goes through.

Order of stages:
1. Access filter in SQL: only chunks whose access label the role may see. Always on.
2. Version filter in SQL: only versions in force today (or on `as_of`). Flag: versions.
3. Candidates: top-N by vector similarity, plus top-N by keyword rank. Flag: hybrid.
4. Combined score: vector and keyword scores, each scaled to 0..1 among the candidates.
5. Re-rank: small bonuses for recent and more trusted sources. Flag: rerank.
Query-time alias expansion (flag: aliases) adds official glossary terms to the query and
switches to the alias-resolved index columns.

Restricted chunks never enter the candidate set, so they cannot influence ranking, score
scaling, result counts, or explain output.
"""

import re
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from kb.access import allowed_access
from kb.config import (
    CANDIDATES,
    KB_SCHEMA,
    KEYWORD_WEIGHT,
    RECENCY_HALF_LIFE_DAYS,
    RECENCY_WEIGHT,
    REFERENCE_DATE,
    TEXT_SEARCH_CONFIG,
    TOP_K,
    TRUST_WEIGHT,
)
from kb.embed import Embedder, to_pgvector
from kb.models import Role, ScoreBreakdown, SearchResult
from kb.store import CHUNK_COLUMNS, chunk_from_row, latest_run
from kb.tagging import Glossary, resolved_terms


class SearchError(ValueError):
    """The search cannot run (e.g. index built with a different embedding model)."""


@dataclass(frozen=True)
class SearchConfig:
    """Which stages run. `kb eval --compare` measures each one by switching it on in turn."""

    name: str = "default"
    versions: bool = True  # filter to versions in force (today or as_of)
    hybrid: bool = True  # add keyword candidates and keyword score
    rerank: bool = True  # recency and trust bonuses
    aliases: bool = True  # query-time alias expansion + alias-resolved index columns
    top_k: int = TOP_K
    candidates: int = CANDIDATES


DEFAULT_CONFIG = SearchConfig()

# Cumulative configurations for evaluation, in the order of the README results table.
COMPARE_ORDER = ["vector", "hybrid", "rerank", "aliases"]
CONFIGS: dict[str, SearchConfig] = {
    # Not in the comparison table: plain vector search without the version filter, to show
    # what the filter itself prevents (superseded and draft versions ranked first).
    "naive": SearchConfig("naive", versions=False, hybrid=False, rerank=False, aliases=False),
    "vector": SearchConfig("vector", hybrid=False, rerank=False, aliases=False),
    "hybrid": SearchConfig("hybrid", hybrid=True, rerank=False, aliases=False),
    "rerank": SearchConfig("rerank", hybrid=True, rerank=True, aliases=False),
    "aliases": SearchConfig("aliases", hybrid=True, rerank=True, aliases=True),
}
CONFIGS["default"] = replace(CONFIGS["aliases"], name="default")


def expand_query(query: str, glossary: Glossary) -> str:
    """Append the official terms of any aliases in the query ("limit KK" + "Kartu Kredit")."""
    terms = resolved_terms(query, glossary)
    return f"{query} {' '.join(terms)}" if terms else query


def keyword_query(text: str) -> str:
    """OR-query of the words in `text`, for to_tsquery. Questions rarely contain every word of
    the answer, so any shared word counts and ts_rank rewards matching more of them.
    Only letters and digits reach the tsquery, so user input cannot inject tsquery syntax."""
    words = sorted({w.lower() for w in re.findall(r"[0-9A-Za-z]+", text)})
    return " | ".join(words)


def recency_score(last_updated: date, on: date) -> float:
    """1.0 for a source updated on `on`, halving every RECENCY_HALF_LIFE_DAYS before it."""
    age_days = max((on - last_updated).days, 0)
    return 0.5 ** (age_days / RECENCY_HALF_LIFE_DAYS)


def trust_score(trust: int) -> float:
    """Trust tier 1 (official policy) -> 1.0 ... tier 4 (chat) -> 0.0."""
    return (4 - trust) / 3


def _scale(values: list[float]) -> list[float]:
    """Min-max scale to 0..1 so vector and keyword scores are comparable."""
    low, high = min(values), max(values)
    if high == low:
        return [1.0 if high > 0 else 0.0 for _ in values]
    return [(v - low) / (high - low) for v in values]


_CANDIDATE_SQL = """
WITH allowed AS (
    SELECT * FROM {chunks}
    WHERE access = ANY(%(access)s)
      AND (valid_until IS NULL OR valid_until >= %(on)s)
      AND (
        NOT %(versions)s
        OR (%(as_of)s::date IS NULL AND status = 'active'
            AND effective_from <= %(on)s AND (effective_to IS NULL OR effective_to >= %(on)s))
        OR (%(as_of)s::date IS NOT NULL AND status <> 'draft'
            AND effective_from <= %(on)s AND (effective_to IS NULL OR effective_to >= %(on)s))
      )
),
by_vector AS (
    SELECT chunk_id FROM allowed
    ORDER BY {embedding} <=> %(qvec)s::vector, chunk_id
    LIMIT %(n)s
),
by_keyword AS (
    SELECT chunk_id FROM allowed
    WHERE %(hybrid)s AND {tsv} @@ to_tsquery({ts_config}, %(tsq)s)
    ORDER BY ts_rank_cd({tsv}, to_tsquery({ts_config}, %(tsq)s)) DESC, chunk_id
    LIMIT %(n)s
)
SELECT {columns},
       1 - ({embedding} <=> %(qvec)s::vector) AS vector_raw,
       CASE WHEN %(hybrid)s AND {tsv} @@ to_tsquery({ts_config}, %(tsq)s)
            THEN ts_rank_cd({tsv}, to_tsquery({ts_config}, %(tsq)s)) ELSE 0 END AS keyword_raw
FROM allowed
WHERE chunk_id IN (SELECT chunk_id FROM by_vector UNION SELECT chunk_id FROM by_keyword)
"""


def _candidates(
    conn: psycopg.Connection,
    params: dict[str, Any],
    config: SearchConfig,
    schema: str,
) -> list[dict[str, Any]]:
    suffix = "" if config.aliases else "_raw"
    query = sql.SQL(_CANDIDATE_SQL).format(
        chunks=sql.Identifier(schema, "chunks"),
        embedding=sql.Identifier(f"embedding{suffix}"),
        tsv=sql.Identifier(f"tsv{suffix}"),
        ts_config=sql.Literal(TEXT_SEARCH_CONFIG),
        columns=sql.SQL(", ").join(map(sql.Identifier, CHUNK_COLUMNS)),
    )
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def _check_index_model(conn: psycopg.Connection, embedder: Embedder, schema: str) -> None:
    run = latest_run(conn, schema)
    if run is None:
        raise SearchError("the knowledge base is empty; run `kb ingest` first")
    if (run["embedding_model"], run["embedding_revision"]) != (embedder.name, embedder.revision):
        raise SearchError(
            f"index was built with {run['embedding_model']}@{run['embedding_revision']}, "
            f"not {embedder.name}@{embedder.revision}; re-run `kb ingest`"
        )


def search(
    conn: psycopg.Connection,
    query: str,
    role: Role | str,
    *,
    embedder: Embedder,
    glossary: Glossary,
    as_of: date | None = None,
    config: SearchConfig = DEFAULT_CONFIG,
    schema: str = KB_SCHEMA,
) -> list[SearchResult]:
    """Search the knowledge base as `role`. There is no role-less mode: an unknown or empty
    role raises ValueError before the database is queried."""
    access = allowed_access(role)  # validates the role first
    query = query.strip()
    if not query:
        return []
    _check_index_model(conn, embedder, schema)

    effective_query = expand_query(query, glossary) if config.aliases else query
    tsq = keyword_query(effective_query)
    on = as_of or REFERENCE_DATE
    params = {
        "access": access,
        "on": on,
        "as_of": as_of,
        "versions": config.versions,
        "qvec": to_pgvector(embedder.embed_query(effective_query)),
        "hybrid": config.hybrid and bool(tsq),
        "tsq": tsq or "x",  # never empty: to_tsquery('') warns; unused when hybrid is off
        "n": config.candidates,
    }
    rows = _candidates(conn, params, config, schema)
    if not rows:
        return []

    vector = _scale([float(r["vector_raw"]) for r in rows])
    keyword = _scale([float(r["keyword_raw"]) for r in rows]) if params["hybrid"] else None

    scored = []
    for i, row in enumerate(rows):
        combined = vector[i]
        if keyword is not None:
            combined = (1 - KEYWORD_WEIGHT) * vector[i] + KEYWORD_WEIGHT * keyword[i]
        recency = trust = None
        final = combined
        if config.rerank:
            recency = recency_score(row["last_updated"], on)
            trust = trust_score(int(row["trust"]))
            final += RECENCY_WEIGHT * recency + TRUST_WEIGHT * trust
        breakdown = ScoreBreakdown(
            vector=round(vector[i], 6),
            keyword=round(keyword[i], 6) if keyword is not None else None,
            recency=round(recency, 6) if recency is not None else None,
            trust=round(trust, 6) if trust is not None else None,
            final=round(final, 6),
        )
        scored.append((breakdown, row))

    # Highest score first; ties broken by chunk_id so results are deterministic.
    scored.sort(key=lambda item: (-item[0].final, item[1]["chunk_id"]))
    return [
        SearchResult(rank=rank, chunk=chunk_from_row(row), scores=breakdown)
        for rank, (breakdown, row) in enumerate(scored[: config.top_k], start=1)
    ]


def format_results(results: list[SearchResult], *, explain: bool) -> str:
    """Human-readable results. `explain` adds score components and metadata."""
    if not results:
        return "No results."
    lines = []
    for result in results:
        chunk, meta, s = result.chunk, result.chunk.source, result.scores
        first_line = chunk.text.splitlines()[0][:100]
        lines.append(f"{result.rank}. [{s.final:.3f}] {chunk.chunk_id}  {first_line}")
        if explain:
            parts = [f"vector {s.vector:.3f}"]
            if s.keyword is not None:
                parts.append(f"keyword {s.keyword:.3f}")
            if s.recency is not None and s.trust is not None:
                parts.append(f"recency {s.recency:.3f}")
                parts.append(f"trust {s.trust:.3f}")
            lines.append(f"     scores   {' | '.join(parts)}")
            lines.append(
                f"     source   {meta.source_id} v{meta.version} ({meta.status}) | "
                f"{chunk.lineage.location}"
            )
            lines.append(
                f"     owner    {meta.owner} / {meta.team} | access {meta.access} | "
                f"trust {int(meta.trust)} | updated {meta.last_updated}"
            )
            body = " ".join(chunk.text.split())
            lines.append(f"     text     {body[:240]}{'...' if len(body) > 240 else ''}")
    return "\n".join(lines)


def result_to_dict(result: SearchResult) -> dict[str, Any]:
    """JSON form of a result. CLI `--json`, the API, and the MCP server all use this, so the
    three interfaces return exactly the same fields."""
    chunk, meta, s = result.chunk, result.chunk.source, result.scores
    return {
        "rank": result.rank,
        "chunk_id": chunk.chunk_id,
        "source_id": meta.source_id,
        "file_path": meta.file_path,
        "location": chunk.lineage.location,
        "text": chunk.text,
        "access": meta.access.value,
        "doc_family": meta.doc_family,
        "version": meta.version,
        "status": meta.status.value,
        "effective_from": meta.effective_from.isoformat(),
        "effective_to": meta.effective_to.isoformat() if meta.effective_to else None,
        "owner": meta.owner,
        "team": meta.team,
        "trust": int(meta.trust),
        "last_updated": meta.last_updated.isoformat(),
        "scores": {
            "final": s.final,
            "vector": s.vector,
            "keyword": s.keyword,
            "recency": s.recency,
            "trust": s.trust,
        },
    }
