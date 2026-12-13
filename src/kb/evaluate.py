"""Evaluation: run the labelled queries through `search()` and measure the results.

Metrics (per configuration):
- Hit@5            an expected source is among the top 5 (queries with expected sources)
- MRR              mean of 1 / rank of the first expected source (0 when missing)
- Stale@1          the first result is a must_not source or contains a must_not_text string
- Leak rate        any result whose access label the role may not see (every query)
- Alias Hit@5      Hit@5 on queries tagged `alias`
- Version accuracy the first result is an expected source, on `draft` and `as_of` queries
- Duplicate recall planted duplicates (data/known_issues.yaml) dropped by the last ingestion

Every run is saved to evals/results/ (never overwritten) with everything needed to
reproduce it, and summarized as one line in evals/EXPERIMENTS.md.
"""

import hashlib
import json
import subprocess
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import psycopg
import yaml
from pydantic import BaseModel, ConfigDict, Field

from kb import PIPELINE_VERSION, config
from kb.access import allowed_access
from kb.embed import Embedder
from kb.models import Role, SearchResult
from kb.search import SearchConfig, search
from kb.sources import dataset_hash, load_sources
from kb.store import latest_run, run_log
from kb.tagging import Glossary

DUPLICATE_TYPES = ("duplicate", "near-duplicate")
DUPLICATE_REASONS = ("exact_duplicate", "near_duplicate", "duplicate_row")


class EvalError(ValueError):
    """The evaluation cannot run (invalid query set, or index out of date)."""


class EvalQuery(BaseModel):
    """One labelled query from evals/queries.yaml."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    query: str = Field(min_length=1)
    role: Role
    as_of: date | None = None
    expected: list[str]
    must_not: list[str]
    must_not_text: list[str] = Field(default_factory=list)
    tags: list[str] = Field(min_length=1)


class RetrievedItem(BaseModel):
    rank: int
    chunk_id: str
    source_id: str
    access: str
    final: float
    vector: float | None
    keyword: float | None
    recency: float | None
    trust: float | None


class QueryOutcome(BaseModel):
    """Per-query result. None means the metric does not apply to this query."""

    id: str
    query: str
    role: str
    as_of: date | None
    tags: list[str]
    expected: list[str]
    retrieved: list[RetrievedItem]
    hit: bool | None
    reciprocal_rank: float | None
    stale: bool | None
    leak: bool
    version_correct: bool | None


class Metrics(BaseModel):
    hit_at_5: float | None
    mrr: float | None
    stale_at_1: float | None
    leak_rate: float
    alias_hit_at_5: float | None
    version_accuracy: float | None
    duplicate_recall: float | None
    counts: dict[str, int]
    hit_at_5_by_tag: dict[str, float]


class EvalRun(BaseModel):
    """Everything needed to reproduce and compare one evaluation run."""

    timestamp: datetime
    git_commit: str
    config_name: str
    config: dict[str, Any]
    embedding_model: str
    embedding_revision: str
    pipeline_version: str
    ingestion_run_id: str
    dataset_hash: str
    query_set_hash: str
    note: str
    metrics: Metrics
    duplicates: dict[str, list[str]]
    queries: list[QueryOutcome]


# ---------- inputs ----------


def load_queries(path: Path, known_sources: set[str]) -> list[EvalQuery]:
    """Read and validate the query set. Unknown source ids or duplicate ids fail loudly."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise EvalError(f"{path}: expected a list of queries")
    queries = [EvalQuery(**item) for item in raw]
    ids = [q.id for q in queries]
    if len(ids) != len(set(ids)):
        raise EvalError(f"{path}: duplicate query ids")
    for q in queries:
        if unknown := sorted(set(q.expected + q.must_not) - known_sources):
            raise EvalError(f"{q.id}: unknown source ids {unknown}")
    return queries


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_commit(repo: Path) -> str:
    """Current commit, with '+dirty' when tracked files have uncommitted changes."""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            # Tracked files only: new result files must not mark the run as dirty.
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return f"{head}+dirty" if dirty else head


def settings_snapshot(search_config: SearchConfig) -> dict[str, Any]:
    """The search flags plus every threshold and weight that can change results."""
    return {
        **asdict(search_config),
        "reference_date": config.REFERENCE_DATE.isoformat(),
        "keyword_weight": config.KEYWORD_WEIGHT,
        "recency_weight": config.RECENCY_WEIGHT,
        "trust_weight": config.TRUST_WEIGHT,
        "recency_half_life_days": config.RECENCY_HALF_LIFE_DAYS,
        "text_search_config": config.TEXT_SEARCH_CONFIG,
        "near_dup_threshold": config.NEAR_DUP_THRESHOLD,
        "near_dup_shingle_words": config.NEAR_DUP_SHINGLE_WORDS,
        "min_chunk_chars": config.MIN_CHUNK_CHARS,
        "max_chunk_chars": config.MAX_CHUNK_CHARS,
    }


# ---------- scoring ----------


def score_query(query: EvalQuery, results: list[SearchResult]) -> QueryOutcome:
    """Compute every per-query metric from the ranked results."""
    sources = [r.chunk.source.source_id for r in results]
    allowed = set(allowed_access(query.role))

    hit = rr = None
    if query.expected:
        ranks = [i for i, s in enumerate(sources, start=1) if s in query.expected]
        hit = bool(ranks)
        rr = 1 / ranks[0] if ranks else 0.0

    stale = None
    if query.must_not or query.must_not_text:
        stale = bool(results) and (
            sources[0] in query.must_not
            or any(text in results[0].chunk.text for text in query.must_not_text)
        )

    version_correct = None
    if {"draft", "as_of"} & set(query.tags) and query.expected:
        version_correct = bool(sources) and sources[0] in query.expected

    retrieved = [
        RetrievedItem(
            rank=r.rank,
            chunk_id=r.chunk.chunk_id,
            source_id=r.chunk.source.source_id,
            access=r.chunk.source.access.value,
            final=r.scores.final,
            vector=r.scores.vector,
            keyword=r.scores.keyword,
            recency=r.scores.recency,
            trust=r.scores.trust,
        )
        for r in results
    ]
    return QueryOutcome(
        id=query.id,
        query=query.query,
        role=query.role.value,
        as_of=query.as_of,
        tags=query.tags,
        expected=query.expected,
        retrieved=retrieved,
        hit=hit,
        reciprocal_rank=rr,
        stale=stale,
        leak=any(item.access not in allowed for item in retrieved),
        version_correct=version_correct,
    )


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _rate(flags: list[bool | None]) -> float | None:
    applicable = [float(f) for f in flags if f is not None]
    return _mean(applicable)


def expected_duplicates(known_issues_yaml: Path) -> set[tuple[str, str]]:
    """(file, location) pairs of planted duplicates that ingestion should drop."""
    issues = yaml.safe_load(known_issues_yaml.read_text(encoding="utf-8"))["issues"]
    return {
        (drop["file"], drop["location"])
        for issue in issues
        if issue["type"] in DUPLICATE_TYPES
        for drop in issue["expected_drops"]
    }


def duplicate_report(
    planted: set[tuple[str, str]], log: list[dict[str, Any]]
) -> tuple[float | None, dict[str, list[str]]]:
    """Recall of planted duplicates, plus what was found, missed, and dropped unexpectedly."""
    dropped = {
        (row["file_path"], row["location"])
        for row in log
        if row["action"] == "dropped" and row["reason"] in DUPLICATE_REASONS
    }
    found, missed, extra = planted & dropped, planted - dropped, dropped - planted
    recall = round(len(found) / len(planted), 4) if planted else None

    def fmt(pairs: set[tuple[str, str]]) -> list[str]:
        return sorted(f"{file} [{location}]" for file, location in pairs)

    return recall, {"found": fmt(found), "missed": fmt(missed), "unexpected": fmt(extra)}


def aggregate(outcomes: list[QueryOutcome], duplicate_recall: float | None) -> Metrics:
    """Combine per-query outcomes into the run's metrics."""
    alias = [o for o in outcomes if "alias" in o.tags]
    tags = sorted({t for o in outcomes for t in o.tags})
    by_tag = {
        tag: rate
        for tag in tags
        if (rate := _rate([o.hit for o in outcomes if tag in o.tags])) is not None
    }
    return Metrics(
        hit_at_5=_rate([o.hit for o in outcomes]),
        mrr=_mean([o.reciprocal_rank for o in outcomes if o.reciprocal_rank is not None]),
        stale_at_1=_rate([o.stale for o in outcomes]),
        leak_rate=_rate([o.leak for o in outcomes]) or 0.0,
        alias_hit_at_5=_rate([o.hit for o in alias]),
        version_accuracy=_rate([o.version_correct for o in outcomes]),
        duplicate_recall=duplicate_recall,
        counts={
            "queries": len(outcomes),
            "with_expected": sum(o.hit is not None for o in outcomes),
            "with_must_not": sum(o.stale is not None for o in outcomes),
            "alias": sum(o.hit is not None for o in alias),
            "version": sum(o.version_correct is not None for o in outcomes),
            "leaks": sum(o.leak for o in outcomes),
        },
        hit_at_5_by_tag=by_tag,
    )


# ---------- running ----------


def run_eval(
    conn: psycopg.Connection,
    *,
    data_dir: Path,
    queries_path: Path,
    search_config: SearchConfig,
    embedder: Embedder,
    glossary: Glossary,
    note: str = "",
    repo: Path = Path("."),
    schema: str = config.KB_SCHEMA,
) -> EvalRun:
    """Evaluate one search configuration against the current index."""
    run = latest_run(conn, schema)
    if run is None:
        raise EvalError("the knowledge base is empty; run `kb ingest` first")
    current_hash = dataset_hash(data_dir)
    if run["dataset_hash"] != current_hash:
        raise EvalError("the index was built from different data; re-run `kb ingest`")

    catalog = load_sources(data_dir / "sources.yaml")
    queries = load_queries(queries_path, set(catalog))
    outcomes = [
        score_query(
            q,
            search(
                conn,
                q.query,
                q.role,
                embedder=embedder,
                glossary=glossary,
                as_of=q.as_of,
                config=search_config,
                schema=schema,
            ),
        )
        for q in queries
    ]
    recall, duplicates = duplicate_report(
        expected_duplicates(data_dir / "known_issues.yaml"), run_log(conn, run["run_id"], schema)
    )
    return EvalRun(
        timestamp=datetime.now(UTC),
        git_commit=git_commit(repo),
        config_name=search_config.name,
        config=settings_snapshot(search_config),
        embedding_model=embedder.name,
        embedding_revision=embedder.revision,
        pipeline_version=PIPELINE_VERSION,
        ingestion_run_id=run["run_id"],
        dataset_hash=current_hash,
        query_set_hash=file_sha256(queries_path),
        note=note,
        metrics=aggregate(outcomes, recall),
        duplicates=duplicates,
        queries=outcomes,
    )


def save_result(result: EvalRun, results_dir: Path) -> Path:
    """Write the run as JSON. Existing files are never overwritten."""
    results_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{result.timestamp:%Y%m%dT%H%M%SZ}_{result.config_name}"
    path = results_dir / f"{stem}.json"
    counter = 1
    while path.exists():
        counter += 1
        path = results_dir / f"{stem}_{counter}.json"
    path.write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


EXPERIMENTS_HEADER = (
    "# Experiments\n\n"
    "One line per evaluation run, appended by `kb eval`. Never edit or delete lines.\n\n"
    "| Date (UTC) | Config | Hit@5 | MRR | Stale@1 | Leak | Alias Hit@5 | Version acc. "
    "| Dup. recall | Commit | Result file | Note |\n"
    "|---|---|---|---|---|---|---|---|---|---|---|---|\n"
)


def _fmt(value: float | None) -> str:
    return "–" if value is None else f"{value:.3f}"


def append_experiment(result: EvalRun, result_path: Path, experiments_md: Path) -> None:
    """Append one summary line to evals/EXPERIMENTS.md (created if missing)."""
    if not experiments_md.exists():
        experiments_md.write_text(EXPERIMENTS_HEADER, encoding="utf-8")
    m = result.metrics
    cells = [
        f"{result.timestamp:%Y-%m-%d %H:%M}",
        result.config_name,
        _fmt(m.hit_at_5),
        _fmt(m.mrr),
        _fmt(m.stale_at_1),
        _fmt(m.leak_rate),
        _fmt(m.alias_hit_at_5),
        _fmt(m.version_accuracy),
        _fmt(m.duplicate_recall),
        result.git_commit[:12] + ("+dirty" if result.git_commit.endswith("+dirty") else ""),
        result_path.name,
        result.note.replace("|", "/") or "–",
    ]
    with experiments_md.open("a", encoding="utf-8") as f:
        f.write("| " + " | ".join(cells) + " |\n")


def comparison_table(results: list[EvalRun]) -> str:
    """Markdown table of the key metrics, one row per configuration."""
    lines = [
        "| Configuration | Hit@5 | MRR | Stale@1 | Leak rate | Alias Hit@5 | Version acc. |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        m = r.metrics
        lines.append(
            f"| {r.config_name} | {_fmt(m.hit_at_5)} | {_fmt(m.mrr)} | {_fmt(m.stale_at_1)} | "
            f"{_fmt(m.leak_rate)} | {_fmt(m.alias_hit_at_5)} | {_fmt(m.version_accuracy)} |"
        )
    return "\n".join(lines)


def summary_text(result: EvalRun) -> str:
    """Metrics plus the queries that missed or ranked a stale source first."""
    m = result.metrics
    lines = [
        f"Config {result.config_name}  ({m.counts['queries']} queries, "
        f"index {result.ingestion_run_id})",
        f"  Hit@5 {_fmt(m.hit_at_5)}  MRR {_fmt(m.mrr)}  Stale@1 {_fmt(m.stale_at_1)}  "
        f"Leak {_fmt(m.leak_rate)}  Alias Hit@5 {_fmt(m.alias_hit_at_5)}  "
        f"Version acc. {_fmt(m.version_accuracy)}  Dup. recall {_fmt(m.duplicate_recall)}",
        "  Hit@5 by tag: " + ", ".join(f"{t} {v:.2f}" for t, v in m.hit_at_5_by_tag.items()),
    ]
    checks = {
        "miss": lambda o: o.hit is False,
        "stale": lambda o: bool(o.stale),
        "version": lambda o: o.version_correct is False,
        "LEAK": lambda o: o.leak,
    }
    failed = [(o, [name for name, bad in checks.items() if bad(o)]) for o in result.queries]
    failed = [(o, reasons) for o, reasons in failed if reasons]
    if failed:
        lines.append(f"  Failed queries ({len(failed)}):")
        for o, reasons in failed:
            top = o.retrieved[0].source_id if o.retrieved else "-"
            lines.append(f"    {o.id} [{','.join(reasons)}] {o.query!r} as {o.role} -> top: {top}")
    if result.duplicates["missed"] or result.duplicates["unexpected"]:
        lines.append(f"  Duplicates missed: {result.duplicates['missed']}")
        lines.append(f"  Unexpected drops: {result.duplicates['unexpected']}")
    return "\n".join(lines)


def to_json(result: EvalRun) -> dict[str, Any]:
    """Plain-JSON form (for tests and tools)."""
    return json.loads(result.model_dump_json())
