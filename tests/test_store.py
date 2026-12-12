"""Storage round trip (needs Postgres; skipped when it is not running)."""

from collections.abc import Callable

import psycopg
import pytest

from kb.models import LogAction, LogEntry, LogReason, SourceMetadata
from kb.store import get_chunk, get_source_log, save_run
from tests.db_helpers import make_chunk, summary, temp_schema

pytestmark = pytest.mark.db
MakeMeta = Callable[..., SourceMetadata]


def test_chunk_round_trip_keeps_all_metadata(
    db_conn: psycopg.Connection, make_meta: MakeMeta
) -> None:
    chunk = make_chunk(make_meta("p.pdf"), 1, "Teks contoh.")
    with temp_schema(db_conn, "kb_test_store") as schema:
        save_run(db_conn, summary(chunks=1), [chunk], [], schema=schema)
        assert get_chunk(db_conn, chunk.chunk_id, "staff", schema=schema) == chunk


def test_rerun_replaces_chunks_but_keeps_run_history(
    db_conn: psycopg.Connection, make_meta: MakeMeta
) -> None:
    meta = make_meta("p.pdf")
    with temp_schema(db_conn, "kb_test_store") as schema:
        save_run(
            db_conn,
            summary("run-1", 2),
            [make_chunk(meta, 1, "a", "run-1"), make_chunk(meta, 2, "b", "run-1")],
            [],
            schema=schema,
        )
        save_run(
            db_conn, summary("run-2", 1), [make_chunk(meta, 1, "a", "run-2")], [], schema=schema
        )
        chunks = db_conn.execute(
            f"SELECT chunk_id, ingestion_run_id FROM {schema}.chunks"
        ).fetchall()
        runs = db_conn.execute(
            f"SELECT run_id FROM {schema}.ingestion_runs ORDER BY run_id"
        ).fetchall()
    assert chunks == [(f"{meta.source_id}#001", "run-2")]
    assert runs == [("run-1",), ("run-2",)]


def test_source_log_includes_copies_dropped_in_its_favour(
    db_conn: psycopg.Connection, make_meta: MakeMeta
) -> None:
    meta = make_meta("sop.docx", source_id="sop")
    entry = LogEntry(
        action=LogAction.DROPPED,
        reason=LogReason.EXACT_DUPLICATE,
        source_id="sop_1",
        file_path="sop (1).docx",
        location="whole file",
        access="internal",
        detail="identical content",
        duplicate_of_source="sop",
        duplicate_of_location="whole file",
    )
    with temp_schema(db_conn, "kb_test_store") as schema:
        save_run(db_conn, summary(chunks=1), [make_chunk(meta, 1, "x")], [entry], schema=schema)
        rows = get_source_log(db_conn, "run-test", "sop", "staff", schema=schema)
    assert [(r["source_id"], r["reason"]) for r in rows] == [("sop_1", "exact_duplicate")]


def test_save_run_is_atomic(db_conn: psycopg.Connection, make_meta: MakeMeta) -> None:
    meta = make_meta("p.pdf")
    good = [make_chunk(meta, 1, "a", "run-1")]
    with temp_schema(db_conn, "kb_test_store") as schema:
        save_run(db_conn, summary("run-1", 1), good, [], schema=schema)
        duplicate_ids = [make_chunk(meta, 1, "b", "run-2"), make_chunk(meta, 1, "c", "run-2")]
        with pytest.raises(psycopg.errors.UniqueViolation):
            save_run(db_conn, summary("run-2", 2), duplicate_ids, [], schema=schema)
        db_conn.rollback()
        rows = db_conn.execute(f"SELECT text FROM {schema}.chunks").fetchall()
    assert rows == [("a",)], "a failed run must leave the previous chunks in place"
