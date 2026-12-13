"""The pipeline on the generated data handles every planted issue it is responsible for.

Issues that are decided at search time (superseded, draft, conflicts, restricted access) are
checked here only for what ingestion must guarantee: those chunks are kept, with metadata.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from kb.config import SYNTHETIC_SEED
from kb.loaders import load_file_source
from kb.loaders.sql import ColumnInfo, TableInfo, build_sql_documents, load_data_dictionary
from kb.models import Chunk, LogAction, LogReason
from kb.pipeline import PipelineResult, run_pipeline
from kb.sources import load_sources
from kb.tagging import load_glossary
from synthetic.generate import generate


@pytest.fixture(scope="module")
def result(tmp_path_factory: pytest.TempPathFactory) -> PipelineResult:
    data = tmp_path_factory.mktemp("data")
    generate(data, SYNTHETIC_SEED)
    catalog = load_sources(data / "sources.yaml")
    documents = [
        load_file_source(data / "raw", meta)
        for meta in catalog.values()
        if not meta.file_path.endswith(".sql")
    ]
    # SQL documents without Postgres: the schema shape that seed.sql creates.
    documents += build_sql_documents(
        catalog["db_seed"],
        "b" * 64,
        [_table("cust", ["cust_id", "cust_seg_cd", "lmt_amt", "open_dt"])],
        {
            k: v
            for k, v in load_data_dictionary(data / "data_dictionary.yaml").items()
            if k.startswith("cust.")
        },
    )
    glossary = load_glossary(data / "glossary.yaml")
    return run_pipeline(
        documents, glossary, run_id="run-test", ingested_at=datetime(2026, 12, 1, tzinfo=UTC)
    )


def _table(name: str, columns: list[str]) -> TableInfo:
    return TableInfo(name, [ColumnInfo(c, "text") for c in columns], 1, [["x"] * len(columns)])


def chunks_of(result: PipelineResult, source_id: str) -> list[Chunk]:
    return [c for c in result.chunks if c.source.source_id == source_id]


def dropped(result: PipelineResult, reason: LogReason) -> list[tuple[str, str, str | None]]:
    return [
        (e.source_id, e.location, e.duplicate_of_source)
        for e in result.log
        if e.action is LogAction.DROPPED and e.reason is reason
    ]


def all_text(result: PipelineResult) -> str:
    return "\n".join(c.text for c in result.chunks)


def test_ki01_ki02_all_versions_kept_with_status(result: PipelineResult) -> None:
    statuses = {
        sid: {c.source.status.value for c in chunks_of(result, sid)}
        for sid in (
            "kebijakan_kartu_kredit_2023",
            "kebijakan_kartu_kredit_2025",
            "kebijakan_kartu_kredit_2026",
        )
    }
    assert statuses == {
        "kebijakan_kartu_kredit_2023": {"superseded"},
        "kebijakan_kartu_kredit_2025": {"active"},
        "kebijakan_kartu_kredit_2026": {"draft"},
    }


def test_ki03_boilerplate_removed(result: PipelineResult) -> None:
    text = "\n".join(c.text for c in chunks_of(result, "kebijakan_kartu_kredit_2025"))
    assert "Dokumen Internal - Kebijakan Kartu Kredit 2025" not in text
    assert "Nomor Dokumen KBJ-KK-2025-01" not in text
    assert "Rp 10.000.000" in text


def test_ki04_exact_duplicate_dropped(result: PipelineResult) -> None:
    assert dropped(result, LogReason.EXACT_DUPLICATE) == [
        ("sop_pengaduan_nasabah_1", "whole file", "sop_pengaduan_nasabah")
    ]
    assert chunks_of(result, "sop_pengaduan_nasabah_1") == []
    assert chunks_of(result, "sop_pengaduan_nasabah")


def test_ki05_duplicate_rows_dropped(result: PipelineResult) -> None:
    rows = dropped(result, LogReason.DUPLICATE_ROW)
    assert [loc for _, loc, _ in rows] == ["sheet 'Suku Bunga' row 4", "sheet 'Suku Bunga' row 8"]
    assert len(chunks_of(result, "suku_bunga_produk")) == 8


def test_ki06_rate_format_normalized(result: PipelineResult) -> None:
    platinum = [c.text for c in chunks_of(result, "suku_bunga_produk") if "KK-PLT" in c.text]
    assert len(platinum) == 1 and "Suku Bunga: 1.5%;" in platinum[0]
    assert "1,5 %" not in all_text(result)


def test_ki07_expired_promos_dropped(result: PipelineResult) -> None:
    assert len(dropped(result, LogReason.EXPIRED)) == 5
    kept = {c.text.split("promo_id: ")[1].split(";")[0] for c in chunks_of(result, "promo")}
    assert kept == {"PRM-06", "PRM-07", "PRM-08", "PRM-09"}


def test_ki08_ki12_conflicting_sources_kept_for_ranking(result: PipelineResult) -> None:
    assert any("Rp 5.000.000" in c.text for c in chunks_of(result, "faq_kartu_kredit"))
    assert any("Rp 5.000.000" in c.text for c in chunks_of(result, "cs_channel"))


def test_ki09_markdown_cleaned(result: PipelineResult) -> None:
    faq = "\n".join(c.text for c in chunks_of(result, "faq_kartu_kredit"))
    for leftover in ("<div", "<span", "<br>", "&nbsp;", "**"):
        assert leftover not in faq
    assert "Iuran tahunan Kartu Gold adalah Rp 250.000 per tahun." in faq


def test_ki10_near_duplicate_dropped(result: PipelineResult) -> None:
    assert dropped(result, LogReason.NEAR_DUPLICATE) == [
        ("faq_kartu_kredit_copy", "whole file", "faq_kartu_kredit")
    ]


def test_ki11_aliases_resolved_in_chat(result: PipelineResult) -> None:
    normalized = "\n".join(c.normalized_text for c in chunks_of(result, "cs_channel"))
    for term in ("Kartu Kredit", "Kartu Kredit Gold", "Kredit Tanpa Agunan", "Limit Kredit"):
        assert term in normalized
    assert all("Istilah resmi" not in c.text for c in result.chunks)  # original text untouched


def test_ki13_restricted_chunks_keep_their_label(result: PipelineResult) -> None:
    audit = chunks_of(result, "temuan_audit_2025")
    assert audit and {c.source.access.value for c in audit} == {"confidential"}


def test_ki14_column_documents_are_searchable_by_meaning(result: PipelineResult) -> None:
    [lmt] = [c for c in chunks_of(result, "db_seed") if c.lineage.location == "column cust.lmt_amt"]
    assert "Batas kredit (limit kredit) nasabah" in lmt.text


def test_every_chunk_has_full_lineage_and_unique_id(result: PipelineResult) -> None:
    ids = [c.chunk_id for c in result.chunks]
    assert len(ids) == len(set(ids))
    for chunk in result.chunks:
        assert chunk.lineage.location and chunk.lineage.source_hash
        assert chunk.lineage.ingestion_run_id == "run-test"


def test_pipeline_is_deterministic(result: PipelineResult, tmp_path: Path) -> None:
    generate(tmp_path, SYNTHETIC_SEED)
    catalog = load_sources(tmp_path / "sources.yaml")
    documents = [
        load_file_source(tmp_path / "raw", m)
        for m in catalog.values()
        if not m.file_path.endswith(".sql")
    ]
    again = run_pipeline(
        documents,
        load_glossary(tmp_path / "glossary.yaml"),
        run_id="run-test",
        ingested_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    file_chunks = [c for c in result.chunks if c.source.source_id != "db_seed"]
    assert again.chunks == file_chunks


def test_expected_drops_in_known_issues_yaml_match_the_log(
    result: PipelineResult, tmp_path: Path
) -> None:
    generate(tmp_path, SYNTHETIC_SEED)
    issues = yaml.safe_load((tmp_path / "known_issues.yaml").read_text())["issues"]
    expected = {(d["file"], d["location"]) for i in issues for d in i["expected_drops"]}
    dropped = {(e.file_path, e.location) for e in result.log if e.action is LogAction.DROPPED}
    assert expected == dropped
