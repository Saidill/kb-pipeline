"""Incremental refresh and the stale report. Refresh tests use generated data in a temp dir,
a throwaway schema, and an embedder that counts what it embeds."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import psycopg
import pytest
import yaml

from kb.config import SYNTHETIC_SEED
from kb.embed import FakeEmbedder
from kb.ingest import ingest
from kb.models import SourceMetadata
from kb.refresh import RefreshError, refresh, stale_report
from kb.sources import dataset_hash
from kb.store import latest_run, stored_chunks
from synthetic import policies
from synthetic.generate import generate
from synthetic.writers import Section, write_docx
from tests.db_helpers import temp_schema

MakeMeta = Callable[..., SourceMetadata]
SCHEMA, SOURCE_SCHEMA = "kb_test_refresh", "kb_test_refresh_src"


class CountingEmbedder(FakeEmbedder):
    """Fake embedder that remembers how many texts it embedded."""

    def __init__(self) -> None:
        self.passages = 0

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        self.passages += len(texts)
        return super().embed_passages(texts)


@dataclass
class Env:
    conn: psycopg.Connection
    data: Path
    embedder: CountingEmbedder
    ingest_run: str

    def refresh(self):  # noqa: ANN201 - returns RefreshResult
        self.embedder.passages = 0
        return refresh(
            self.data, self.conn, self.embedder, schema=SCHEMA, source_schema=SOURCE_SCHEMA
        )

    def run_ids(self) -> dict[str, set[str]]:
        result: dict[str, set[str]] = {}
        for chunk in stored_chunks(self.conn, SCHEMA):
            result.setdefault(chunk.source.source_id, set()).add(chunk.lineage.ingestion_run_id)
        return result


@pytest.fixture
def env(db_conn: psycopg.Connection, tmp_path: Path) -> Iterator[Env]:
    data = tmp_path / "data"
    generate(data, SYNTHETIC_SEED)
    embedder = CountingEmbedder()
    with temp_schema(db_conn, SCHEMA), temp_schema(db_conn, SOURCE_SCHEMA):
        summary, _ = ingest(data, db_conn, embedder, schema=SCHEMA, source_schema=SOURCE_SCHEMA)
        yield Env(db_conn, data, embedder, summary.run_id)


def edit_catalog(data: Path, source_id: str, **changes: object) -> None:
    path = data / "sources.yaml"
    content = yaml.safe_load(path.read_text())
    for entry in content["sources"]:
        if entry["id"] == source_id:
            entry.update(changes)
    path.write_text(yaml.safe_dump(content, sort_keys=False))


@pytest.mark.db
def test_nothing_changed_nothing_written(env: Env) -> None:
    result = env.refresh()
    assert (result.file_changed, result.result_changed, result.removed) == ([], [], [])
    assert result.chunks_written == 0 and env.embedder.passages == 0
    assert all(ids == {env.ingest_run} for ids in env.run_ids().values())


@pytest.mark.db
def test_only_the_modified_source_is_reingested(env: Env) -> None:
    promo = env.data / "raw" / "product" / "promo.csv"
    promo.write_text(promo.read_text().replace("Akhir Tahun", "Akhir Tahun Spesial"))

    result = env.refresh()

    assert result.file_changed == ["promo"]
    assert result.result_changed == [] and result.removed == []
    promo_chunks = [c for c in stored_chunks(env.conn, SCHEMA) if c.source.source_id == "promo"]
    assert env.embedder.passages == 2 * len(promo_chunks)  # two embeddings per chunk, nothing else
    run_ids = env.run_ids()
    assert run_ids.pop("promo") == {result.run_id}
    assert all(ids == {env.ingest_run} for ids in run_ids.values())  # untouched lineage
    assert any("Akhir Tahun Spesial" in c.text for c in promo_chunks)


@pytest.mark.db
def test_edited_original_keeps_its_copy_dropped_as_near_duplicate(env: Env) -> None:
    sections = [*policies.COMPLAINT_SOP_SECTIONS, Section("6. Tambahan", ["Bagian baru."])]
    sop = env.data / "raw" / "policies" / "sop_pengaduan_nasabah.docx"
    write_docx(sop, policies.COMPLAINT_SOP_TITLE, policies.COMPLAINT_SOP_OWNER, sections)

    result = env.refresh()

    assert result.file_changed == ["sop_pengaduan_nasabah"]
    assert result.result_changed == []  # the copy is still dropped, now as a near duplicate
    assert "sop_pengaduan_nasabah_1" not in env.run_ids()


@pytest.mark.db
def test_removing_the_original_brings_its_copy_back(env: Env) -> None:
    """A source whose own file did not change can still need re-indexing."""
    (env.data / "raw" / "policies" / "sop_pengaduan_nasabah.docx").unlink()
    path = env.data / "sources.yaml"
    content = yaml.safe_load(path.read_text())
    content["sources"] = [e for e in content["sources"] if e["id"] != "sop_pengaduan_nasabah"]
    path.write_text(yaml.safe_dump(content, sort_keys=False))

    result = env.refresh()

    assert result.removed == ["sop_pengaduan_nasabah"]
    assert result.result_changed == ["sop_pengaduan_nasabah_1"]  # no longer a duplicate
    assert env.run_ids()["sop_pengaduan_nasabah_1"] == {result.run_id}


@pytest.mark.db
def test_catalog_change_reindexes_with_new_metadata(env: Env) -> None:
    edit_catalog(env.data, "kebijakan_cuti_karyawan", review_by=date(2027, 6, 30))
    result = env.refresh()
    assert result.file_changed == ["kebijakan_cuti_karyawan"]
    cuti = [
        c
        for c in stored_chunks(env.conn, SCHEMA)
        if c.source.doc_family == "kebijakan_cuti_karyawan"
    ]
    assert {c.source.review_by for c in cuti} == {date(2027, 6, 30)}


@pytest.mark.db
def test_removed_source_leaves_the_index(env: Env) -> None:
    (env.data / "raw" / "chats" / "cs_channel.json").unlink()
    path = env.data / "sources.yaml"
    content = yaml.safe_load(path.read_text())
    content["sources"] = [e for e in content["sources"] if e["id"] != "cs_channel"]
    path.write_text(yaml.safe_dump(content, sort_keys=False))

    result = env.refresh()

    assert result.removed == ["cs_channel"]
    assert "cs_channel" not in env.run_ids()


@pytest.mark.db
def test_glossary_change_reaches_every_affected_source(env: Env) -> None:
    path = env.data / "glossary.yaml"
    content = yaml.safe_load(path.read_text())
    content["terms"]["Biaya Keterlambatan"] = ["denda keterlambatan"]
    path.write_text(yaml.safe_dump(content, sort_keys=False, allow_unicode=True))

    result = env.refresh()

    assert result.file_changed == []
    assert result.result_changed == [
        "kebijakan_kartu_kredit_2023",
        "kebijakan_kartu_kredit_2025",
        "kebijakan_kartu_kredit_2026",
    ]


@pytest.mark.db
def test_refresh_updates_the_dataset_hash_for_eval(env: Env) -> None:
    promo = env.data / "raw" / "product" / "promo.csv"
    promo.write_text(promo.read_text() + "")  # same content: hash unchanged
    (env.data / "raw" / "wiki" / "faq_kartu_kredit.md").write_text("# FAQ\n\nIsi baru yang lain.\n")
    env.refresh()
    run = latest_run(env.conn, SCHEMA)
    assert run is not None and run["kind"] == "refresh"
    assert run["dataset_hash"] == dataset_hash(env.data)


@pytest.mark.db
def test_refresh_refuses_a_different_embedding_model(env: Env) -> None:
    class Other(CountingEmbedder):
        name = "other-model"

    with pytest.raises(RefreshError, match="full `kb ingest`"):
        refresh(env.data, env.conn, Other(), schema=SCHEMA, source_schema=SOURCE_SCHEMA)


@pytest.mark.db
def test_refresh_needs_an_existing_index(db_conn: psycopg.Connection, tmp_path: Path) -> None:
    generate(tmp_path, SYNTHETIC_SEED)
    with temp_schema(db_conn, "kb_test_refresh_empty") as schema:
        with pytest.raises(RefreshError, match="run `kb ingest` first"):
            refresh(tmp_path, db_conn, FakeEmbedder(), schema=schema, source_schema=SOURCE_SCHEMA)
        db_conn.execute(f"DROP SCHEMA IF EXISTS {SOURCE_SCHEMA} CASCADE")
        db_conn.commit()


# ---------- stale report (no database) ----------


def test_stale_report_rules(make_meta: MakeMeta) -> None:
    on = date(2026, 12, 1)

    def meta(source_id: str, **kw: object) -> SourceMetadata:
        kw.setdefault("doc_family", source_id)
        return make_meta(f"{source_id}.pdf", source_id=source_id, **kw)

    catalog = {
        m.source_id: m
        for m in [
            meta("overdue", review_by=date(2026, 6, 30)),
            meta("fresh", review_by=date(2027, 1, 1)),
            meta("ended", effective_to=date(2026, 1, 31)),
            meta(
                "old",
                doc_family="pol",
                superseded_by="new",
                effective_from=date(2023, 1, 1),
                effective_to=date(2024, 12, 31),
            ),
            meta("new", doc_family="pol", supersedes="old", effective_from=date(2025, 1, 1)),
            meta(
                "orphan",
                status="superseded",
                effective_from=date(2023, 1, 1),
                effective_to=date(2024, 1, 1),
            ),
            meta(
                "retired_draft_review",
                status="superseded",
                effective_from=date(2023, 1, 1),
                effective_to=date(2024, 1, 1),
                review_by=date(2020, 1, 1),
            ),
        ]
    }
    items = {(i.source_id, i.problem.split(",")[0].split(" since")[0]) for i in stale_report(
        catalog, {"t.col": "pol", "t.ghost": "nowhere"}, on
    )}  # fmt: skip

    assert ("overdue", "review overdue") in items
    assert not any(sid == "fresh" for sid, _ in items)
    assert ("ended", "active but effective_to 2026-01-31 has passed") in items
    assert ("old", "still active") in items  # its successor is in force
    assert ("orphan", "superseded") in items  # superseded_by not set
    assert not any(sid == "retired_draft_review" and "review" in p for sid, p in items)
    assert ("t.ghost", "governed by 'nowhere'") in items
    assert not any(sid == "t.col" for sid, _ in items)


def test_stale_report_on_generated_data(tmp_path: Path) -> None:
    from kb.refresh import governed_families
    from kb.sources import load_sources

    generate(tmp_path, SYNTHETIC_SEED)
    items = stale_report(load_sources(tmp_path / "sources.yaml"), governed_families(tmp_path))
    flagged = {i.source_id for i in items}
    # KI-15: overdue reviews; no version-chain or dictionary problems in the generated data
    assert flagged == {"kebijakan_cuti_karyawan", "faq_kartu_kredit", "faq_kartu_kredit_copy"}
