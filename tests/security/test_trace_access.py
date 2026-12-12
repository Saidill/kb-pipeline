"""Access control for chunk lookup and trace: role x access matrix, unknown roles, and
no leakage through the ingestion log."""

from collections.abc import Callable

import psycopg
import pytest
from typer.testing import CliRunner

from kb.access import allowed_access
from kb.cli import app
from kb.models import Access, LogAction, LogEntry, LogReason, Role, SourceMetadata
from kb.store import get_chunk, get_source_log, save_run
from tests.db_helpers import make_chunk, summary, temp_schema

MakeMeta = Callable[..., SourceMetadata]

# The access table from the spec, written out independently of config.ROLE_ACCESS.
EXPECTED = {
    "staff": {"internal"},
    "cs": {"internal", "cs"},
    "risk": {"internal", "risk"},
    "hr": {"internal", "hr"},
    "audit": {"internal", "cs", "risk", "hr", "confidential"},
}


@pytest.mark.parametrize("role", [r.value for r in Role])
def test_allowed_access_matches_spec(role: str) -> None:
    assert set(allowed_access(role)) == EXPECTED[role]


@pytest.mark.parametrize("role", ["admin", "", "AUDIT", "audit "])
def test_unknown_role_rejected(role: str) -> None:
    with pytest.raises(ValueError):
        allowed_access(role)


def test_cli_trace_rejects_unknown_role_before_touching_the_database() -> None:
    result = CliRunner().invoke(app, ["trace", "promo#001", "--role", "admin"])
    assert result.exit_code != 0
    assert "promo#001" not in result.output  # no lookup happened, nothing echoed back


def test_cli_trace_requires_a_role() -> None:
    result = CliRunner().invoke(app, ["trace", "promo#001"])
    assert result.exit_code != 0


@pytest.mark.db
def test_role_by_access_matrix(db_conn: psycopg.Connection, make_meta: MakeMeta) -> None:
    chunks = [
        make_chunk(make_meta(f"{label}.pdf", source_id=f"src_{label}", access=label), 1, label)
        for label in [a.value for a in Access]
    ]
    with temp_schema(db_conn, "kb_test_security") as schema:
        save_run(db_conn, summary(chunks=len(chunks)), chunks, [], schema=schema)
        for role in [r.value for r in Role]:
            for chunk in chunks:
                found = get_chunk(db_conn, chunk.chunk_id, role, schema=schema)
                allowed = chunk.source.access.value in EXPECTED[role]
                assert (found is not None) is allowed, (role, chunk.source.access.value)


@pytest.mark.db
def test_forbidden_chunk_is_indistinguishable_from_missing(
    db_conn: psycopg.Connection, make_meta: MakeMeta
) -> None:
    secret = make_chunk(make_meta("a.pdf", source_id="secret", access="confidential"), 1, "x")
    with temp_schema(db_conn, "kb_test_security") as schema:
        save_run(db_conn, summary(chunks=1), [secret], [], schema=schema)
        assert get_chunk(db_conn, secret.chunk_id, "cs", schema=schema) is None
        assert get_chunk(db_conn, "does_not_exist#001", "cs", schema=schema) is None


@pytest.mark.db
def test_log_entries_of_restricted_sources_are_hidden(
    db_conn: psycopg.Connection, make_meta: MakeMeta
) -> None:
    public = make_meta("faq.md", source_id="faq")
    leaked = LogEntry(
        action=LogAction.DROPPED,
        reason=LogReason.NEAR_DUPLICATE,
        source_id="secret_copy",
        file_path="audit/secret_copy.md",
        location="whole file",
        access="confidential",
        detail="similarity 0.9",
        duplicate_of_source="faq",
        duplicate_of_location="whole file",
    )
    with temp_schema(db_conn, "kb_test_security") as schema:
        save_run(db_conn, summary(chunks=1), [make_chunk(public, 1, "x")], [leaked], schema=schema)
        assert get_source_log(db_conn, "run-test", "faq", "cs", schema=schema) == []
        assert len(get_source_log(db_conn, "run-test", "faq", "audit", schema=schema)) == 1
