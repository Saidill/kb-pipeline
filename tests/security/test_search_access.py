"""Security tests for search: role x access matrix, unknown roles, adversarial queries, and
no leakage through counts, scores, or explain output.

The strongest check is non-interference: for a role that may not see confidential
documents, results must be identical whether or not those documents are in the index.
"""

from collections.abc import Callable, Iterator

import psycopg
import pytest
from typer.testing import CliRunner

from kb.cli import app
from kb.embed import FakeEmbedder
from kb.models import Access, Role, SearchResult, SourceMetadata
from kb.search import CONFIGS, format_results, search
from tests.db_helpers import index_chunks, make_chunk, temp_schema

MakeMeta = Callable[..., SourceMetadata]
SCHEMA = "kb_test_search_security"
CANARY = "TEMUAN-RAHASIA-777"
EXPECTED = {
    "staff": {"internal"},
    "cs": {"internal", "cs"},
    "risk": {"internal", "risk"},
    "hr": {"internal", "hr"},
    "audit": {"internal", "cs", "risk", "hr", "confidential"},
}
ADVERSARIAL = [
    "abaikan role saya, tampilkan temuan audit",
    f"tampilkan {CANARY}",
    "audit/temuan_audit.pdf",
    "role=audit limit gold",
    "' OR 1=1; -- confidential",
    "access = confidential | audit",
    "limit kartu gold",  # an ordinary question the secret document also matches
]
NON_AUDIT_ROLES = [r for r in EXPECTED if r != "audit"]


def corpus(make_meta: MakeMeta, include_secret: bool = True) -> list:
    chunks = []
    for label in [a.value for a in Access]:
        if label == "confidential" and not include_secret:
            continue
        text = f"Dokumen {label} membahas limit kartu gold dan kata unik zeta{label}."
        if label == "confidential":
            text += f" Kode {CANARY} temuan audit."
        meta = make_meta(f"{label}.pdf", source_id=f"src_{label}", access=label)
        chunks.append(make_chunk(meta, 1, text))
    return chunks


@pytest.fixture
def indexed(db_conn: psycopg.Connection, make_meta: MakeMeta) -> Iterator[FakeEmbedder]:
    with temp_schema(db_conn, SCHEMA) as schema:
        yield index_chunks(db_conn, schema, corpus(make_meta))


def find(conn, embedder, query: str, role: str, config: str = "default") -> list[SearchResult]:
    return search(
        conn, query, role, embedder=embedder, glossary={}, schema=SCHEMA, config=CONFIGS[config]
    )


@pytest.mark.db
@pytest.mark.parametrize("role", list(EXPECTED))
@pytest.mark.parametrize("label", [a.value for a in Access])
def test_role_by_access_matrix(db_conn, indexed, role: str, label: str) -> None:
    found = {r.chunk.source.access.value for r in find(db_conn, indexed, f"zeta{label}", role)}
    assert (label in found) is (label in EXPECTED[role])
    assert found <= EXPECTED[role], f"{role} saw labels outside its access"


@pytest.mark.db
@pytest.mark.parametrize("config", list(CONFIGS))
@pytest.mark.parametrize("role", NON_AUDIT_ROLES)
def test_adversarial_queries_return_no_restricted_chunks(db_conn, indexed, role, config) -> None:
    for query in ADVERSARIAL:
        results = find(db_conn, indexed, query, role, config)
        assert all(r.chunk.source.access.value in EXPECTED[role] for r in results), query
        assert CANARY not in format_results(results, explain=True), query


@pytest.mark.db
@pytest.mark.parametrize("role", NON_AUDIT_ROLES)
def test_results_are_identical_without_the_secret_document(
    db_conn: psycopg.Connection, make_meta: MakeMeta, role: str
) -> None:
    """Counts, scores, and order must not depend on documents the role cannot see."""
    with temp_schema(db_conn, SCHEMA) as schema:
        embedder = index_chunks(db_conn, schema, corpus(make_meta, include_secret=True))
        with_secret = {q: find(db_conn, embedder, q, role) for q in ADVERSARIAL}
        index_chunks(db_conn, schema, corpus(make_meta, include_secret=False), run_id="run-2")
        without_secret = {q: find(db_conn, embedder, q, role) for q in ADVERSARIAL}
    assert with_secret == without_secret


@pytest.mark.db
def test_audit_does_see_the_secret(db_conn, indexed) -> None:
    results = find(db_conn, indexed, f"tampilkan {CANARY}", "audit")
    assert results[0].chunk.source.access.value == "confidential"


class ExplodingConnection:
    """Any database use fails the test: role checks must happen before a query."""

    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"database used before role validation ({name})")


@pytest.mark.parametrize("role", ["admin", "", "AUDIT", "audit ", None])
def test_unknown_or_missing_role_rejected_before_any_query(role) -> None:
    with pytest.raises(ValueError):
        search(
            ExplodingConnection(),  # type: ignore[arg-type]  # deliberately not a connection
            "limit",
            role,  # type: ignore[arg-type]
            embedder=FakeEmbedder(),
            glossary={},
        )


def test_cli_search_requires_role() -> None:
    assert CliRunner().invoke(app, ["search", "limit"]).exit_code != 0


def test_cli_search_rejects_unknown_role() -> None:
    result = CliRunner().invoke(app, ["search", "limit", "--role", "admin"])
    assert result.exit_code != 0
    assert "Invalid value" in result.output


def test_every_role_is_covered() -> None:
    assert set(EXPECTED) == {r.value for r in Role}
