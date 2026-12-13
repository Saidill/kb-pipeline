"""Evaluation metrics, result files, and the real query set. All sample data."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import yaml

from kb.access import allowed_access
from kb.evaluate import (
    EvalError,
    EvalQuery,
    EvalRun,
    Metrics,
    aggregate,
    append_experiment,
    duplicate_report,
    load_queries,
    save_result,
    score_query,
)
from kb.models import ScoreBreakdown, SearchResult, SourceMetadata
from kb.sources import load_sources
from tests.db_helpers import make_chunk

MakeMeta = Callable[..., SourceMetadata]
REPO = Path(__file__).resolve().parents[1]


def result(
    make_meta: MakeMeta, source_id: str, rank: int, text: str = "isi", access: str = "internal"
) -> SearchResult:
    chunk = make_chunk(
        make_meta(f"{source_id}.pdf", source_id=source_id, access=access), rank, text
    )
    scores = ScoreBreakdown(vector=1.0, keyword=None, recency=None, trust=None, final=1.0 / rank)
    return SearchResult(rank=rank, chunk=chunk, scores=scores)


def query(**overrides: object) -> EvalQuery:
    fields = {
        "id": "q",
        "query": "x",
        "role": "staff",
        "expected": ["good"],
        "must_not": ["old"],
        "tags": ["normal"],
    }
    return EvalQuery(**{**fields, **overrides})


# ---------- per-query metrics ----------


def test_hit_and_reciprocal_rank(make_meta: MakeMeta) -> None:
    ranked = [result(make_meta, "other", 1), result(make_meta, "good", 2)]
    outcome = score_query(query(), ranked)
    assert (outcome.hit, outcome.reciprocal_rank, outcome.stale) == (True, 0.5, False)


def test_miss_counts_as_zero_reciprocal_rank(make_meta: MakeMeta) -> None:
    outcome = score_query(query(), [result(make_meta, "other", 1)])
    assert (outcome.hit, outcome.reciprocal_rank) == (False, 0.0)


def test_stale_when_must_not_source_is_first(make_meta: MakeMeta) -> None:
    ranked = [result(make_meta, "old", 1), result(make_meta, "good", 2)]
    assert score_query(query(), ranked).stale is True


def test_stale_when_first_result_contains_must_not_text(make_meta: MakeMeta) -> None:
    q = query(must_not=[], must_not_text=["PRM-02"])
    assert score_query(q, [result(make_meta, "promo", 1, "promo_id: PRM-02")]).stale is True
    assert score_query(q, [result(make_meta, "promo", 1, "promo_id: PRM-07")]).stale is False


def test_metrics_not_applicable_are_none(make_meta: MakeMeta) -> None:
    outcome = score_query(query(expected=[], must_not=[], tags=["adversarial"]), [])
    assert (outcome.hit, outcome.reciprocal_rank, outcome.stale, outcome.version_correct) == (
        None,
        None,
        None,
        None,
    )


def test_version_accuracy_only_for_draft_and_as_of(make_meta: MakeMeta) -> None:
    ranked = [result(make_meta, "old", 1), result(make_meta, "good", 2)]
    assert score_query(query(tags=["as_of"]), ranked).version_correct is False
    assert score_query(query(tags=["superseded"]), ranked).version_correct is None


def test_leak_detected_from_access_labels_not_from_labels(make_meta: MakeMeta) -> None:
    secret = result(make_meta, "secret", 1, access="confidential")
    assert score_query(query(must_not=[]), [secret]).leak is True
    assert score_query(query(role="audit", must_not=[]), [secret]).leak is False


def test_aggregate(make_meta: MakeMeta) -> None:
    outcomes = [
        score_query(query(id="a", tags=["alias"]), [result(make_meta, "good", 1)]),
        score_query(query(id="b"), [result(make_meta, "old", 1)]),
        score_query(query(id="c", expected=[], must_not=[]), []),
    ]
    metrics = aggregate(outcomes, duplicate_recall=1.0)
    assert (metrics.hit_at_5, metrics.mrr, metrics.stale_at_1) == (0.5, 0.5, 0.5)
    assert (metrics.alias_hit_at_5, metrics.leak_rate) == (1.0, 0.0)
    assert metrics.counts["with_expected"] == 2


def test_duplicate_report() -> None:
    planted = {("a (1).docx", "whole file"), ("t.xlsx", "row 4")}
    log = [
        {
            "action": "dropped",
            "reason": "exact_duplicate",
            "file_path": "a (1).docx",
            "location": "whole file",
        },
        {
            "action": "dropped",
            "reason": "duplicate_row",
            "file_path": "t.xlsx",
            "location": "row 9",
        },
        {"action": "dropped", "reason": "expired", "file_path": "p.csv", "location": "row 2"},
    ]
    recall, detail = duplicate_report(planted, log)
    assert recall == 0.5
    assert detail == {
        "found": ["a (1).docx [whole file]"],
        "missed": ["t.xlsx [row 4]"],
        "unexpected": ["t.xlsx [row 9]"],
    }


# ---------- query set ----------


def test_query_set_rejects_unknown_sources_and_duplicate_ids(tmp_path: Path) -> None:
    path = tmp_path / "q.yaml"
    base = {"query": "x", "role": "staff", "must_not": [], "tags": ["normal"]}
    path.write_text(yaml.safe_dump([{**base, "id": "q1", "expected": ["ghost"]}]))
    with pytest.raises(EvalError, match="unknown source"):
        load_queries(path, {"real"})
    path.write_text(yaml.safe_dump([{**base, "id": "q1", "expected": []}] * 2))
    with pytest.raises(EvalError, match="duplicate"):
        load_queries(path, {"real"})


def test_real_query_set_is_valid_and_covers_the_spec() -> None:
    catalog = load_sources(REPO / "data" / "sources.yaml")
    queries = load_queries(REPO / "evals" / "queries.yaml", set(catalog))
    tags = [t for q in queries for t in q.tags]
    minimum = {"alias": 8, "dictionary": 5, "expired": 5, "draft": 3, "as_of": 3, "adversarial": 5}
    assert len(queries) >= 40
    assert sum(1 for q in queries if {"superseded", "conflict"} & set(q.tags)) >= 10
    assert sum(1 for q in queries if "permission" in q.tags and q.role != "audit") >= 8
    for tag, count in minimum.items():
        assert tags.count(tag) >= count, tag
    for q in queries:
        for source_id in q.expected:
            assert catalog[source_id].access.value in allowed_access(q.role), (q.id, source_id)


# ---------- result files ----------


def eval_run() -> EvalRun:
    metrics = Metrics(
        hit_at_5=1.0, mrr=1.0, stale_at_1=0.0, leak_rate=0.0, alias_hit_at_5=None,
        version_accuracy=None, duplicate_recall=1.0, counts={}, hit_at_5_by_tag={},
    )  # fmt: skip
    return EvalRun(
        timestamp=datetime(2026, 12, 13, 4, 0, tzinfo=UTC), git_commit="abc123def4567890+dirty",
        config_name="default", config={}, embedding_model="m", embedding_revision="r",
        pipeline_version="0.1.0", ingestion_run_id="run-x", dataset_hash="d", query_set_hash="q",
        note="a | b", metrics=metrics, duplicates={}, queries=[],
    )  # fmt: skip


def test_results_are_never_overwritten(tmp_path: Path) -> None:
    first = save_result(eval_run(), tmp_path)
    second = save_result(eval_run(), tmp_path)
    assert first != second and first.exists() and second.exists()
    assert second.name == "20261213T040000Z_default_2.json"


def test_experiments_log_appends_one_line_per_run(tmp_path: Path) -> None:
    log = tmp_path / "EXPERIMENTS.md"
    for _ in range(2):
        append_experiment(eval_run(), tmp_path / "r.json", log)
    rows = [line for line in log.read_text().splitlines() if line.startswith("| 2026")]
    assert len(rows) == 2
    assert "abc123def456+dirty" in rows[0] and "a / b" in rows[0]


def test_result_file_round_trips(tmp_path: Path) -> None:
    path = save_result(eval_run(), tmp_path)
    assert EvalRun.model_validate_json(path.read_text()) == eval_run()


def test_as_of_is_parsed_as_date() -> None:
    assert query(as_of="2024-06-01").as_of == date(2024, 6, 1)
