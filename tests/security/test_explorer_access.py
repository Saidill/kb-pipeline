"""Security tests for the Retrieval Explorer endpoints: every one is role-scoped, counts
come only from visible items, forbidden and missing look the same, and the CLI agrees."""

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from kb.api import create_app
from kb.cli import app as cli_app
from kb.config import SYNTHETIC_SEED, database_url
from kb.embed import FakeEmbedder
from kb.evaluate import EvalRun, Metrics, QueryOutcome, RetrievedItem
from kb.loaders import load_file_source
from kb.models import Access, LogAction, LogEntry, LogReason, SourceMetadata
from kb.pipeline import run_pipeline
from kb.sources import load_sources
from kb.tagging import load_glossary
from synthetic.generate import generate
from tests.db_helpers import index_chunks, make_chunk, temp_schema
from tests.security.test_search_access import EXPECTED

SCHEMA = "kb_test_explorer"
MakeMeta = Callable[..., SourceMetadata]
LABELS = [a.value for a in Access]
ROLES = list(EXPECTED)
ROLE_ENDPOINTS = [
    "/chunks/x%23001/trace",
    "/ingestion/runs",
    "/ingestion/runs/run-test",
    "/ingestion/sources",
    "/evals/20261213T000000Z_default",
    "/search?q=x",
]


def connect() -> psycopg.Connection:
    return psycopg.connect(database_url())


def client(data_dir: Path, evals_dir: Path, schema: str = SCHEMA) -> TestClient:
    app = create_app(
        embedder=FakeEmbedder(),
        glossary={},
        connect=connect,
        schema=schema,
        data_dir=data_dir,
        evals_dir=evals_dir,
    )
    return TestClient(app)


def log_entry(label: str, action: LogAction, reason: LogReason) -> LogEntry:
    return LogEntry(
        action=action,
        reason=reason,
        source_id=f"src_{label}",
        file_path=f"{label}.pdf",
        location="whole file" if action is LogAction.DROPPED else "page 1",
        access=label,
        detail=f"detail for {label}",
    )


@pytest.fixture
def per_label(
    db_conn: psycopg.Connection, make_meta: MakeMeta, tmp_path: Path
) -> Iterator[TestClient]:
    """One chunk, one dropped item, and one fix per access label."""
    chunks = [
        make_chunk(make_meta(f"{label}.pdf", source_id=f"src_{label}", access=label), 1, label)
        for label in LABELS
    ]
    log = [log_entry(label, LogAction.DROPPED, LogReason.EXPIRED) for label in LABELS]
    log += [log_entry(label, LogAction.FIXED, LogReason.HTML_REMOVED) for label in LABELS]
    with temp_schema(db_conn, SCHEMA) as schema:
        index_chunks(db_conn, schema, chunks, log=log)
        yield client(tmp_path, tmp_path, schema)


# ---------- role validation ----------


@pytest.mark.parametrize("endpoint", ROLE_ENDPOINTS)
@pytest.mark.parametrize("role", [None, "admin", "", "AUDIT"])
def test_every_endpoint_rejects_unknown_or_missing_role(
    tmp_path: Path, endpoint: str, role: str | None
) -> None:
    def no_db() -> psycopg.Connection:
        raise AssertionError("database used before role validation")

    api = TestClient(
        create_app(embedder=FakeEmbedder(), glossary={}, connect=no_db, schema=SCHEMA,
                   data_dir=tmp_path, evals_dir=tmp_path)
    )  # fmt: skip
    separator = "&" if "?" in endpoint else "?"
    url = endpoint if role is None else f"{endpoint}{separator}role={role}"
    assert api.get(url).status_code == 422


# ---------- trace ----------


@pytest.mark.db
@pytest.mark.parametrize("role", ROLES)
def test_trace_matrix_and_cli_agree(
    per_label: TestClient, role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KB_SCHEMA", SCHEMA)
    for label in LABELS:
        response = per_label.get(f"/chunks/src_{label}%23001/trace", params={"role": role})
        cli = CliRunner().invoke(cli_app, ["trace", f"src_{label}#001", "--role", role])
        allowed = label in EXPECTED[role]
        assert response.status_code == (200 if allowed else 404), (role, label)
        assert (cli.exit_code == 0) is allowed, (role, label)
        if not allowed:
            missing = per_label.get("/chunks/nope%23001/trace", params={"role": role})
            assert response.json() == missing.json() == {"detail": "not found"}


# ---------- ingestion ----------


@pytest.mark.db
@pytest.mark.parametrize("role", ROLES)
def test_run_counts_include_only_visible_items(per_label: TestClient, role: str) -> None:
    [run] = per_label.get("/ingestion/runs", params={"role": role}).json()
    assert run["dropped"] == run["fixed"] == len(EXPECTED[role])
    detail = per_label.get(f"/ingestion/runs/{run['run_id']}", params={"role": role}).json()
    labels = {item["file_path"].removesuffix(".pdf") for item in detail["items"]}
    assert labels == EXPECTED[role]
    assert sum(detail["by_reason"].values()) == 2 * len(EXPECTED[role])
    assert per_label.get("/ingestion/runs/nope", params={"role": role}).status_code == 404


@pytest.mark.db
@pytest.mark.parametrize("role", ROLES)
def test_sources_view_on_generated_data(
    db_conn: psycopg.Connection, tmp_path: Path, role: str
) -> None:
    data = tmp_path / "data"
    generate(data, SYNTHETIC_SEED)
    catalog = load_sources(data / "sources.yaml")
    file_sources = [m for m in catalog.values() if not m.file_path.endswith(".sql")]
    documents = [load_file_source(data / "raw", m) for m in file_sources]
    result = run_pipeline(
        documents, load_glossary(data / "glossary.yaml"), run_id="run-test",
        ingested_at=datetime.now(UTC),
    )  # fmt: skip
    with temp_schema(db_conn, SCHEMA) as schema:
        index_chunks(db_conn, schema, result.chunks, log=result.log)
        response = client(data, tmp_path, schema).get("/ingestion/sources", params={"role": role})
    sources = response.json()
    assert {s["access"] for s in sources} <= EXPECTED[role]
    assert {s["source_id"] for s in sources} == {
        sid for sid, m in catalog.items() if m.access.value in EXPECTED[role]
    }
    if role != "audit":
        assert "temuan_audit" not in response.text and "TEMUAN" not in response.text


# ---------- search explain ----------


@pytest.mark.db
def test_excluded_counts_only_see_the_roles_own_sources(
    db_conn: psycopg.Connection, make_meta: MakeMeta, tmp_path: Path
) -> None:
    text = "Limit kartu gold adalah lima juta rupiah."
    current = make_meta(
        "cur.pdf", source_id="cur", doc_family="pol", effective_from=date(2025, 1, 1)
    )
    secret_old = make_meta(
        "old.pdf", source_id="secret_old", doc_family="secret", access="confidential",
        status="superseded", effective_from=date(2023, 1, 1), effective_to=date(2024, 12, 31),
    )  # fmt: skip
    chunks = [make_chunk(current, 1, text), make_chunk(secret_old, 1, text)]
    with temp_schema(db_conn, SCHEMA) as schema:
        index_chunks(db_conn, schema, chunks)
        api = client(tmp_path, tmp_path, schema)
        params = {"q": "limit kartu gold", "explain": "true"}
        as_cs = api.get("/search", params={**params, "role": "cs"}).json()
        as_audit = api.get("/search", params={**params, "role": "audit"}).json()
    assert as_cs["excluded"] == {}
    assert as_audit["excluded"] == {"superseded": 1}


# ---------- evaluation ----------


def saved_eval(evals_dir: Path) -> str:
    def item(source_id: str, access: str) -> RetrievedItem:
        return RetrievedItem(rank=1, chunk_id=f"{source_id}#001", source_id=source_id,
                             access=access, final=1.0, vector=1.0, keyword=None, recency=None,
                             trust=None)  # fmt: skip

    outcome = QueryOutcome(
        id="q1", query="temuan audit", role="audit", as_of=None, tags=["permission"],
        expected=["temuan_audit_2025"], retrieved=[item("temuan_audit_2025", "confidential"),
        item("faq_kartu_kredit", "internal")], hit=True, reciprocal_rank=1.0, stale=False,
        leak=False, version_correct=None,
    )  # fmt: skip
    metrics = Metrics(
        hit_at_5=1.0, mrr=1.0, stale_at_1=0.0, leak_rate=0.0, alias_hit_at_5=None,
        version_accuracy=None, duplicate_recall=1.0, counts={"queries": 1}, hit_at_5_by_tag={},
    )  # fmt: skip
    run = EvalRun(
        timestamp=datetime(2026, 12, 13, tzinfo=UTC), git_commit="abc", config_name="default",
        config={}, embedding_model="m", embedding_revision="r", pipeline_version="0.1.0",
        ingestion_run_id="run", dataset_hash="d", query_set_hash="q", note="",
        metrics=metrics, queries=[outcome],
        duplicates={"found": ["audit/temuan_audit_2025.pdf [whole file]",
                              "wiki/faq_kartu_kredit_copy.md [whole file]"],
                    "missed": [], "unexpected": []},
    )  # fmt: skip
    result_id = "20261213T000000Z_default"
    (evals_dir / f"{result_id}.json").write_text(run.model_dump_json())
    return result_id


@pytest.mark.parametrize("role", ROLES)
def test_eval_detail_is_redacted_for_the_role(tmp_path: Path, role: str) -> None:
    data = tmp_path / "data"
    generate(data, SYNTHETIC_SEED)
    evals = tmp_path / "evals"
    evals.mkdir()
    result_id = saved_eval(evals)
    api = client(data, evals)
    body = api.get(f"/evals/{result_id}", params={"role": role})
    [query] = body.json()["queries"]
    if role == "audit":
        assert query["expected"] == ["temuan_audit_2025"] and len(query["retrieved"]) == 2
    else:
        assert "temuan_audit" not in body.text
        assert [r["source_id"] for r in query["retrieved"]] == ["faq_kartu_kredit"]
    listing = api.get("/evals").json()
    assert "queries" not in listing[0] and "temuan_audit" not in str(listing)


@pytest.mark.parametrize("result_id", ["..%2F..%2Fpyproject", "x", "20261213T000000Z_DEFAULT"])
def test_eval_ids_are_validated(tmp_path: Path, result_id: str) -> None:
    response = client(tmp_path, tmp_path).get(f"/evals/{result_id}", params={"role": "audit"})
    assert response.status_code == 404
