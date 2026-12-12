"""Tests for structure-aware chunking and glossary tagging. All text is sample data."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from kb import PIPELINE_VERSION
from kb.chunk import DraftChunk, chunk_document, is_heading
from kb.config import MAX_CHUNK_CHARS
from kb.models import Document, DocumentPart, SourceMetadata
from kb.tagging import GlossaryError, build_chunks, load_glossary, normalize_text, resolved_terms
from tests.conftest import SAMPLE_HASH

MakeMeta = Callable[..., SourceMetadata]
BODY = "Isi bagian ini adalah kalimat lengkap yang menjelaskan aturan dengan cukup jelas."


def doc(
    meta: SourceMetadata, *parts: tuple[str, str], fields: list[dict] | None = None
) -> Document:
    fields = fields or [{} for _ in parts]
    return Document(
        source=meta,
        source_hash=SAMPLE_HASH,
        parts=[
            DocumentPart(location=loc, text=t, fields=f)
            for (loc, t), f in zip(parts, fields, strict=True)
        ],
    )


@pytest.mark.parametrize(
    "line,expected",
    [("3. Jenis Kartu", True), ("Ringkasan", True), ("Kalimat biasa.", False), ("- butir", False)],
)
def test_is_heading(line: str, expected: bool) -> None:
    assert is_heading(line) is expected


def test_pdf_chunks_follow_sections_across_pages(make_meta: MakeMeta) -> None:
    pages = (
        ("page 1", f"Judul Dokumen\n1. Tujuan\n{BODY}\n2. Ruang Lingkup\n{BODY}"),
        ("page 2", f"{BODY}\n3. Penutup\n{BODY}"),
    )
    drafts = chunk_document(doc(make_meta("x.pdf"), *pages))

    assert [d.location for d in drafts] == [
        "page 1, section 'Judul Dokumen' + page 1, section '1. Tujuan'",  # title merged forward
        "page 1 to page 2, section '2. Ruang Lingkup'",  # section spans two pages
        "page 2, section '3. Penutup'",
    ]
    assert drafts[0].text.startswith("Judul Dokumen\n1. Tujuan")


def test_tiny_prose_part_merged_into_next(make_meta: MakeMeta) -> None:
    drafts = chunk_document(
        doc(make_meta("x.docx"), ("section '(intro)'", "Judul"), ("section 'A'", f"A\n{BODY}"))
    )
    assert len(drafts) == 1
    assert drafts[0].location == "section '(intro)' + section 'A'"


def test_oversized_section_split_at_lines(make_meta: MakeMeta) -> None:
    long_text = "\n".join([BODY] * (MAX_CHUNK_CHARS // len(BODY) * 3))
    drafts = chunk_document(doc(make_meta("x.md"), ("heading 'A'", long_text)))
    assert len(drafts) > 1
    assert all(len(d.text) <= MAX_CHUNK_CHARS for d in drafts)
    assert drafts[0].location == "heading 'A' (part 1)"


def test_table_rows_become_chunks_with_context(make_meta: MakeMeta) -> None:
    meta = make_meta("t.xlsx", doc_family="suku_bunga_produk")
    rows = doc(meta, ("sheet 'S' row 2", "Kode: A"), fields=[{"sheet": "S", "Kode": "A"}])
    [draft] = chunk_document(rows)
    assert draft.text == "Suku Bunga Produk (S): Kode: A"
    assert draft.location == "sheet 'S' row 2"


# ---------- tagging ----------

GLOSSARY = {
    "Kartu Kredit": ["KK", "CC", "kartu kredit"],
    "Limit Kredit": ["plafon", "lmt"],
    "Kredit Tanpa Agunan": ["KTA"],
}


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Limit KK Gold berapa?", ["Kartu Kredit"]),
        ("plafon KTA naik", ["Kredit Tanpa Agunan", "Limit Kredit"]),
        ("kolom lmt_amt", ["Limit Kredit"]),  # underscore is a word separator
        ("kk kecil bukan alias", []),  # all-caps aliases are case-sensitive
        ("KKB bukan KK", ["Kartu Kredit"]),  # whole words only: 'KKB' alone would not match
        ("Kartu Kredit dan KK", []),  # official term already written out
    ],
)
def test_resolved_terms(text: str, expected: list[str]) -> None:
    assert resolved_terms(text, GLOSSARY) == expected


def test_normalize_text_appends_terms_and_keeps_original() -> None:
    assert normalize_text("Plafon KK", GLOSSARY) == (
        "Plafon KK\n\nIstilah resmi: Kartu Kredit; Limit Kredit"
    )
    assert normalize_text("Tidak ada alias.", GLOSSARY) == "Tidak ada alias."


def test_glossary_alias_conflict_rejected(tmp_path: Path) -> None:
    path = tmp_path / "glossary.yaml"
    path.write_text(yaml.safe_dump({"terms": {"A": ["x"], "B": ["X"]}}))
    with pytest.raises(GlossaryError, match="belongs to"):
        load_glossary(path)


def test_build_chunks_ids_and_lineage(make_meta: MakeMeta) -> None:
    meta = make_meta("p.pdf")
    drafts = [DraftChunk(meta, SAMPLE_HASH, f"page {i}", f"Teks KK {i}") for i in (1, 2)]
    at = datetime(2026, 12, 1, tzinfo=UTC)

    chunks = build_chunks(drafts, GLOSSARY, run_id="run-test", ingested_at=at)

    assert [c.chunk_id for c in chunks] == [f"{meta.source_id}#001", f"{meta.source_id}#002"]
    lineage = chunks[1].lineage
    assert (lineage.location, lineage.source_hash, lineage.ingestion_run_id) == (
        "page 2",
        SAMPLE_HASH,
        "run-test",
    )
    assert lineage.pipeline_version == PIPELINE_VERSION and lineage.ingested_at == at
    assert chunks[0].source == meta
    assert chunks[0].text == "Teks KK 1" and "Kartu Kredit" in chunks[0].normalized_text
