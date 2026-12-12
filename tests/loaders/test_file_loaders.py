"""Unit tests for the file loaders, using small sample fixtures built in a temp dir."""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from kb.loaders.base import LoaderError
from kb.loaders.chat_json import load_chat_json
from kb.loaders.docx import load_docx
from kb.loaders.excel_csv import load_csv, load_xlsx
from kb.loaders.markdown import load_markdown
from kb.loaders.pdf import load_pdf
from kb.models import SourceMetadata
from synthetic.writers import PdfSpec, Section, SheetSpec, write_docx, write_pdf, write_xlsx

MakeMeta = Callable[..., SourceMetadata]


def test_pdf_one_part_per_page(tmp_path: Path, make_meta: MakeMeta) -> None:
    path = tmp_path / "sample.pdf"
    spec = PdfSpec(
        title="Contoh Kebijakan",
        author="Tim Contoh",
        sections=[
            Section("1. Satu", ["Isi halaman satu."], page_break_after=True),
            Section("2. Dua", ["Isi halaman dua."]),
        ],
        header_text="HEADER CONTOH",
    )
    write_pdf(path, spec)

    doc = load_pdf(path, make_meta("sample.pdf"))

    assert [p.location for p in doc.parts] == ["page 1", "page 2"]
    assert "Isi halaman satu." in doc.parts[0].text
    assert "Isi halaman dua." in doc.parts[1].text
    assert all("HEADER CONTOH" in p.text for p in doc.parts)  # kept; cleaning removes it
    assert doc.source_hash == hashlib.sha256(path.read_bytes()).hexdigest()


def test_docx_splits_on_heading_1_and_marks_bullets(tmp_path: Path, make_meta: MakeMeta) -> None:
    path = tmp_path / "sample.docx"
    write_docx(
        path,
        "Judul Contoh",
        "Tim Contoh",
        [
            Section("1. Tujuan", ["Paragraf tujuan."]),
            Section("2. Daftar", ["- poin a", "- poin b"]),
        ],
    )

    doc = load_docx(path, make_meta("sample.docx"))

    assert [p.location for p in doc.parts] == [
        "section '(intro)'",
        "section '1. Tujuan'",
        "section '2. Daftar'",
    ]
    assert doc.parts[0].text == "Judul Contoh"
    assert doc.parts[2].text == "2. Daftar\n- poin a\n- poin b"


def test_xlsx_rows_keep_duplicates_and_sheet_row_numbers(
    tmp_path: Path, make_meta: MakeMeta
) -> None:
    path = tmp_path / "sample.xlsx"
    write_xlsx(
        path,
        "Tim Contoh",
        [
            SheetSpec(
                "Tarif", ["Kode", "Nilai"], [["A", "1%"], ["A", "1%"], [None, None], ["B", 2]]
            ),
            SheetSpec("Catatan", ["No", "Isi"], [[1, "catatan"]]),
        ],
    )

    doc = load_xlsx(path, make_meta("sample.xlsx"))

    assert [p.location for p in doc.parts] == [
        "sheet 'Tarif' row 2",
        "sheet 'Tarif' row 3",  # duplicate row is kept for the dedup step to log
        "sheet 'Tarif' row 5",  # empty row 4 is skipped, numbering still matches Excel
        "sheet 'Catatan' row 2",
    ]
    assert doc.parts[0].text == "Kode: A; Nilai: 1%"
    assert doc.parts[2].fields == {"sheet": "Tarif", "Kode": "B", "Nilai": "2"}


def test_xlsx_rejects_duplicate_header(tmp_path: Path, make_meta: MakeMeta) -> None:
    path = tmp_path / "bad.xlsx"
    write_xlsx(path, "Tim Contoh", [SheetSpec("S", ["Kode", "Kode"], [["A", "B"]])])
    with pytest.raises(LoaderError, match="header"):
        load_xlsx(path, make_meta("bad.xlsx"))


def test_csv_rows_with_fields(tmp_path: Path, make_meta: MakeMeta) -> None:
    path = tmp_path / "sample.csv"
    path.write_text("id,valid_until\nP1,2025-01-31\nP2,2027-01-31\n", encoding="utf-8")

    doc = load_csv(path, make_meta("sample.csv"))

    assert [p.location for p in doc.parts] == ["row 2", "row 3"]
    assert doc.parts[0].fields == {"id": "P1", "valid_until": "2025-01-31"}
    assert doc.parts[1].text == "id: P2; valid_until: 2027-01-31"


@pytest.mark.parametrize(
    "content,error",
    [("", "empty"), ("a,b\n1,2,3\n", "expected 2 columns"), (",b\n1,2\n", "header")],
)
def test_csv_fails_loudly_on_bad_input(
    tmp_path: Path, make_meta: MakeMeta, content: str, error: str
) -> None:
    path = tmp_path / "bad.csv"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(LoaderError, match=error):
        load_csv(path, make_meta("bad.csv"))


def test_markdown_heading_paths_and_fenced_code(tmp_path: Path, make_meta: MakeMeta) -> None:
    path = tmp_path / "sample.md"
    path.write_text(
        "Teks pembuka.\n"
        "# Judul\n"
        "<div>tidak ditutup\n"
        "## Bagian A\n"
        "Isi A.\n"
        "```\n"
        "# bukan heading, ini di dalam code block\n"
        "```\n"
        "### Sub A1\n"
        "Isi A1.\n"
        "## Bagian B\n"
        "Isi B.\n",
        encoding="utf-8",
    )

    doc = load_markdown(path, make_meta("sample.md"))

    assert [p.location for p in doc.parts] == [
        "heading '(intro)'",
        "heading 'Judul'",
        "heading 'Judul > Bagian A'",
        "heading 'Judul > Bagian A > Sub A1'",
        "heading 'Judul > Bagian B'",
    ]
    assert "<div>tidak ditutup" in doc.parts[1].text  # raw text kept for cleaning
    assert "# bukan heading" in doc.parts[2].text


def test_chat_one_part_per_thread(tmp_path: Path, make_meta: MakeMeta) -> None:
    path = tmp_path / "chat.json"
    message = {"author": "agent_x", "timestamp": "2026-01-01T09:00:00+07:00"}
    path.write_text(
        json.dumps(
            {
                "threads": [
                    {
                        "thread_id": "t-1",
                        "messages": [
                            {**message, "message_id": "m-1", "text": "Tanya KK"},
                            {**message, "message_id": "m-2", "text": "Jawab"},
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    doc = load_chat_json(path, make_meta("chat.json"))

    assert len(doc.parts) == 1
    part = doc.parts[0]
    assert part.location == "thread t-1 messages m-1..m-2"
    assert part.fields == {"thread_id": "t-1", "message_ids": "m-1,m-2"}
    assert part.text.splitlines()[0] == "[2026-01-01T09:00:00+07:00] agent_x: Tanya KK"


def test_chat_message_missing_key_fails(tmp_path: Path, make_meta: MakeMeta) -> None:
    path = tmp_path / "chat.json"
    path.write_text(json.dumps({"threads": [{"thread_id": "t", "messages": [{"text": "x"}]}]}))
    with pytest.raises(LoaderError, match="missing"):
        load_chat_json(path, make_meta("chat.json"))


def test_file_without_text_fails(tmp_path: Path, make_meta: MakeMeta) -> None:
    path = tmp_path / "empty.md"
    path.write_text("\n\n", encoding="utf-8")
    with pytest.raises(LoaderError, match="no text"):
        load_markdown(path, make_meta("empty.md"))
