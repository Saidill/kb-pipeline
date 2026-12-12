"""Integration tests: every generated source loads into the expected Documents."""

from pathlib import Path

import psycopg
import pytest

from kb.config import SOURCE_DB_SCHEMA, SYNTHETIC_SEED
from kb.loaders import LoaderError, load_all, load_file_source
from kb.models import Document
from kb.sources import SourceCatalogError, load_sources
from synthetic.generate import generate


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("data")
    generate(out, SYNTHETIC_SEED)
    return out


@pytest.fixture(scope="module")
def file_docs(data_dir: Path) -> dict[str, Document]:
    catalog = load_sources(data_dir / "sources.yaml")
    return {
        source_id: load_file_source(data_dir / "raw", meta)
        for source_id, meta in catalog.items()
        if not meta.file_path.endswith(".sql")
    }


def locations(doc: Document) -> list[str]:
    return [part.location for part in doc.parts]


def test_every_file_source_loads_with_its_metadata(data_dir: Path, file_docs: dict) -> None:
    catalog = load_sources(data_dir / "sources.yaml")
    assert len(file_docs) == 13
    for source_id, doc in file_docs.items():
        assert doc.source == catalog[source_id]
        assert all(part.text.strip() for part in doc.parts)


def test_pdf_pages(file_docs: dict[str, Document]) -> None:
    assert locations(file_docs["kebijakan_kartu_kredit_2025"]) == ["page 1", "page 2", "page 3"]


def test_exact_duplicate_files_have_the_same_hash(file_docs: dict[str, Document]) -> None:
    original, copy = file_docs["sop_pengaduan_nasabah"], file_docs["sop_pengaduan_nasabah_1"]
    assert original.source_hash == copy.source_hash
    assert original.text == copy.text


def test_spreadsheet_rows_include_planted_duplicates(file_docs: dict[str, Document]) -> None:
    rates = file_docs["suku_bunga_produk"]
    assert len(rates.parts) == 10  # 8 products + 2 duplicate rows
    assert [p.fields["Kode Produk"] for p in rates.parts].count("KK-GLD") == 2


def test_promo_rows_expose_valid_until(file_docs: dict[str, Document]) -> None:
    promos = file_docs["promo"]
    assert len(promos.parts) == 9
    assert promos.parts[0].fields["valid_until"] == "2025-12-31"


def test_markdown_and_chat_locations(file_docs: dict[str, Document]) -> None:
    faq = locations(file_docs["faq_kartu_kredit"])
    assert "heading 'FAQ Kartu Kredit > Berapa limit kartu kredit?'" in faq
    chat = file_docs["cs_channel"]
    assert len(chat.parts) == 5
    assert chat.parts[0].fields["message_ids"] == "msg-0001,msg-0002,msg-0003"


def test_load_all_requires_db_for_sql(data_dir: Path) -> None:
    with pytest.raises(LoaderError, match="database connection"):
        load_all(data_dir, conn=None)


def test_load_all_rejects_unregistered_file(tmp_path: Path) -> None:
    generate(tmp_path, SYNTHETIC_SEED)
    (tmp_path / "raw" / "wiki" / "catatan_baru.md").write_text("# Halaman baru tanpa metadata")
    with pytest.raises(SourceCatalogError, match="catatan_baru.md"):
        load_all(tmp_path, conn=None)


@pytest.mark.db
def test_load_all_with_database(data_dir: Path, db_conn: psycopg.Connection) -> None:
    docs = load_all(data_dir, db_conn)

    sql_docs = [d for d in docs if d.source.source_id == "db_seed"]
    sql_locations = [d.parts[0].location for d in sql_docs]
    assert len(docs) == 13 + len(sql_docs)
    assert sql_locations[:2] == ["table cust", "column cust.cust_id"]
    assert len(sql_docs) == 3 + 11  # 3 tables + 11 columns
    lmt = next(d for d in sql_docs if d.parts[0].location == "column cust.lmt_amt")
    assert "Batas kredit (limit kredit) nasabah" in lmt.parts[0].text
    assert lmt.parts[0].fields["governed_by"] == "kebijakan_kartu_kredit"

    schemas = db_conn.execute(
        "SELECT DISTINCT table_schema FROM information_schema.tables WHERE table_name = 'cust'"
    ).fetchall()
    assert schemas == [(SOURCE_DB_SCHEMA,)]
