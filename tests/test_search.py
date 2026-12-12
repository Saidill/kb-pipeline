"""Search behaviour: version filter, as-of, ranking stages, and determinism.

Uses the fake embedder and a throwaway schema; all text is sample data."""

from collections.abc import Callable, Iterator
from datetime import date

import psycopg
import pytest

from kb.embed import FakeEmbedder
from kb.models import SourceMetadata
from kb.search import (
    CONFIGS,
    SearchConfig,
    SearchError,
    expand_query,
    keyword_query,
    recency_score,
    search,
    trust_score,
)
from tests.db_helpers import index_chunks, make_chunk, temp_schema

MakeMeta = Callable[..., SourceMetadata]
GLOSSARY = {"Kartu Kredit": ["KK"], "Limit Kredit": ["plafon"]}
SCHEMA = "kb_test_search"


# ---------- pure helpers ----------


def test_expand_query_adds_official_terms() -> None:
    assert expand_query("plafon KK", GLOSSARY) == "plafon KK Kartu Kredit Limit Kredit"
    assert expand_query("tanpa alias", GLOSSARY) == "tanpa alias"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Limit Gold", "gold | limit"),
        ("a & b | !c :* (d)", "a | b | c | d"),  # tsquery operators never reach Postgres
        ("' OR 1=1; --", "1 | or"),
        ("???", ""),
    ],
)
def test_keyword_query_is_sanitized(text: str, expected: str) -> None:
    assert keyword_query(text) == expected


def test_recency_and_trust_scores() -> None:
    assert recency_score(date(2026, 12, 1), date(2026, 12, 1)) == 1.0
    assert recency_score(date(2025, 12, 1), date(2026, 12, 1)) == pytest.approx(0.5, abs=0.01)
    assert recency_score(date(2027, 1, 1), date(2026, 12, 1)) == 1.0  # never above 1
    assert [trust_score(t) for t in (1, 2, 3, 4)] == [
        1.0,
        pytest.approx(2 / 3),
        pytest.approx(1 / 3),
        0.0,
    ]


# ---------- against Postgres ----------


@pytest.fixture
def corpus(db_conn: psycopg.Connection, make_meta: MakeMeta) -> Iterator[FakeEmbedder]:
    """Three versions of a policy, a wiki page with an old value, and a chat thread."""

    def meta(source_id: str, **kw: object) -> SourceMetadata:
        return make_meta(f"{source_id}.pdf", source_id=source_id, **kw)

    old = meta(
        "policy_2023",
        doc_family="policy",
        version="2023",
        status="superseded",
        effective_from=date(2023, 1, 1),
        effective_to=date(2024, 12, 31),
        last_updated=date(2022, 12, 1),
    )
    current = meta(
        "policy_2025",
        doc_family="policy",
        version="2025",
        effective_from=date(2025, 1, 1),
        last_updated=date(2024, 12, 1),
    )
    draft = meta(
        "policy_2026",
        doc_family="policy",
        version="2026",
        status="draft",
        effective_from=date(2027, 1, 1),
        last_updated=date(2026, 11, 1),
    )
    # Same text as the current policy, older and less trusted. Its id sorts first, so only
    # re-ranking (not the chunk_id tie-break) can put the policy above it.
    wiki = meta("a_wiki", trust=3, effective_from=date(2023, 1, 1), last_updated=date(2023, 3, 1))
    chat = meta("chat", trust=4, effective_from=date(2026, 1, 1), last_updated=date(2026, 11, 1))
    chunks = [
        make_chunk(old, 1, "Limit kartu gold adalah lima juta rupiah."),
        make_chunk(current, 1, "Limit kartu gold adalah sepuluh juta rupiah."),
        make_chunk(draft, 1, "Limit kartu gold adalah lima belas juta rupiah."),
        make_chunk(wiki, 1, "Limit kartu gold adalah sepuluh juta rupiah."),
        make_chunk(
            chat,
            1,
            "Plafon KK gold berapa ya?",
            normalized_text="Plafon KK gold berapa ya? Kartu Kredit Limit Kredit",
        ),
    ]  # fmt: skip
    with temp_schema(db_conn, SCHEMA) as schema:
        yield index_chunks(db_conn, schema, chunks)


def ids(results: list) -> list[str]:
    return [r.chunk.chunk_id for r in results]


def run(conn: psycopg.Connection, embedder: FakeEmbedder, query: str, **kw: object) -> list:
    return search(conn, query, "staff", embedder=embedder, glossary=GLOSSARY, schema=SCHEMA, **kw)


@pytest.mark.db
def test_default_returns_only_versions_in_force_today(db_conn, corpus) -> None:
    found = ids(run(db_conn, corpus, "limit kartu gold"))
    assert "policy_2025#001" in found
    assert "policy_2023#001" not in found  # superseded
    assert "policy_2026#001" not in found  # newest, but a draft not yet in force


@pytest.mark.db
def test_as_of_returns_the_version_in_force_that_day(db_conn, corpus) -> None:
    found = ids(run(db_conn, corpus, "limit kartu gold", as_of=date(2024, 6, 1)))
    assert "policy_2023#001" in found
    assert "policy_2025#001" not in found and "policy_2026#001" not in found
    later = ids(run(db_conn, corpus, "limit kartu gold", as_of=date(2027, 2, 1)))
    assert "policy_2026#001" not in later  # drafts never count, whatever the date


@pytest.mark.db
def test_version_filter_can_be_switched_off_for_evaluation(db_conn, corpus) -> None:
    config = SearchConfig("no-versions", versions=False, top_k=10)
    found = ids(run(db_conn, corpus, "limit kartu gold", config=config))
    assert {"policy_2023#001", "policy_2025#001", "policy_2026#001"} <= set(found)


@pytest.mark.db
def test_rerank_puts_the_trusted_current_source_first(db_conn, corpus) -> None:
    results = run(db_conn, corpus, "limit kartu gold sepuluh juta", config=CONFIGS["rerank"])
    assert ids(results)[:2] == ["policy_2025#001", "a_wiki#001"]
    top = results[0].scores
    assert top.recency is not None and top.trust == 1.0


@pytest.mark.db
def test_without_rerank_the_matching_wiki_wins(db_conn, corpus) -> None:
    results = run(db_conn, corpus, "limit kartu gold sepuluh juta", config=CONFIGS["hybrid"])
    assert ids(results)[:2] == ["a_wiki#001", "policy_2025#001"]  # a tie, broken by chunk_id
    assert results[0].scores.recency is None and results[0].scores.trust is None


@pytest.mark.db
def test_alias_expansion_finds_official_term(db_conn, corpus) -> None:
    with_aliases = ids(run(db_conn, corpus, "Kartu Kredit", config=CONFIGS["aliases"]))
    assert with_aliases[0] == "chat#001"  # chat only says "KK"; normalized text has the term


@pytest.mark.db
def test_scores_and_order_are_deterministic(db_conn, corpus) -> None:
    first = run(db_conn, corpus, "limit kartu gold")
    second = run(db_conn, corpus, "limit kartu gold")
    assert first == second
    finals = [r.scores.final for r in first]
    assert finals == sorted(finals, reverse=True)
    assert [r.rank for r in first] == list(range(1, len(first) + 1))


@pytest.mark.db
def test_empty_query_returns_nothing(db_conn, corpus) -> None:
    assert run(db_conn, corpus, "   ") == []


@pytest.mark.db
def test_index_built_with_another_model_is_rejected(db_conn, corpus) -> None:
    class OtherEmbedder(FakeEmbedder):
        name = "other-model"

    with pytest.raises(SearchError, match="re-run `kb ingest`"):
        run(db_conn, OtherEmbedder(), "limit")
