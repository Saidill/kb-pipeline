"""Unit tests for normalization, deduplication, and expiry. All text is sample data."""

from collections.abc import Callable
from datetime import date

import pytest

from kb.clean import (
    clean_markdown,
    drop_duplicate_documents,
    drop_duplicate_rows,
    drop_expired,
    find_boilerplate,
    jaccard,
    join_wrapped_lines,
    normalize_document,
    normalize_percentages,
    normalize_whitespace,
    shingles,
)
from kb.models import Document, DocumentPart, LogReason, SourceMetadata
from tests.conftest import SAMPLE_HASH

MakeMeta = Callable[..., SourceMetadata]
LONG = "Baris ini sengaja dibuat cukup panjang supaya dianggap sebagai baris yang terpotong oleh"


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


# ---------- normalization ----------


def test_normalize_whitespace() -> None:
    assert normalize_whitespace("a  b  \t c \n\n\n\nd ") == "a b c\n\nd"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1,5 %", "1.5%"),
        ("bunga 1,75% per bulan", "bunga 1.75% per bulan"),
        ("2 %", "2%"),
        ("1.5%", "1.5%"),
        ("Rp 10.000.000", "Rp 10.000.000"),  # Rupiah thousands separators are untouched
        ("Rp 1,5 juta", "Rp 1,5 juta"),  # a decimal comma without '%' is untouched
    ],
)
def test_normalize_percentages(raw: str, expected: str) -> None:
    assert normalize_percentages(raw) == expected


def test_join_wrapped_lines() -> None:
    text = f"{LONG}\nlebar halaman.\nJudul Pendek\n{LONG}\n- butir tetap baris baru."
    assert join_wrapped_lines(text).splitlines() == [
        f"{LONG} lebar halaman.",
        "Judul Pendek",
        LONG,
        "- butir tetap baris baru.",
    ]


def test_find_boilerplate_masks_page_numbers() -> None:
    pages = [
        "HEADER\nIsi satu\nFooter | Halaman 1",
        "HEADER\nIsi dua\nFooter | Halaman 2",
        "HEADER\nIsi tiga\nFooter | Halaman 3",
    ]
    assert find_boilerplate(pages) == {"HEADER", "Footer | Halaman #"}
    assert find_boilerplate(pages[:1]) == set()  # one page: nothing can be called repeated


def test_pdf_boilerplate_removed_and_logged(make_meta: MakeMeta) -> None:
    pages = [("page 1", "HEADER\nIsi satu."), ("page 2", "HEADER\nIsi dua.")]
    cleaned, log = normalize_document(doc(make_meta("x.pdf"), *pages))
    assert [p.text for p in cleaned.parts] == ["Isi satu.", "Isi dua."]
    assert [e.reason for e in log] == [LogReason.BOILERPLATE_REMOVED]


def test_clean_markdown() -> None:
    raw = '<div class="x">\n* satu\n+ dua\n**Penting: belum ditutup\nA&nbsp;B<br>\n'
    cleaned, fixes = clean_markdown(raw)
    assert "<" not in cleaned and "&nbsp;" not in cleaned and "**" not in cleaned
    assert "- satu" in cleaned and "- dua" in cleaned
    assert [reason for reason, _ in fixes] == [LogReason.HTML_REMOVED, LogReason.MARKDOWN_FIXED]


def test_markdown_fixes_logged_with_location(make_meta: MakeMeta) -> None:
    _, log = normalize_document(doc(make_meta("x.md"), ("heading 'A'", "Teks <span>x</span>")))
    assert log[0].reason is LogReason.HTML_REMOVED
    assert log[0].location == "heading 'A'"
    assert "<span>" in log[0].detail


def test_number_format_fixed_in_fields(make_meta: MakeMeta) -> None:
    cleaned, log = normalize_document(
        doc(make_meta("x.csv"), ("row 2", "Bunga: 1,5 %"), fields=[{"Bunga": "1,5 %"}])
    )
    assert cleaned.parts[0].text == "Bunga: 1.5%"
    assert cleaned.parts[0].fields == {"Bunga": "1.5%"}
    assert log[0].reason is LogReason.NUMBER_FORMAT_FIXED


# ---------- duplicates ----------


def test_shingles_and_jaccard() -> None:
    a = shingles("satu dua tiga empat")
    assert a == {("satu", "dua", "tiga"), ("dua", "tiga", "empat")}
    assert jaccard(a, a) == 1.0
    assert jaccard(a, shingles("lima enam tujuh")) == 0.0


FAQ = (
    "Limit maksimum Kartu Gold adalah lima juta rupiah. Iuran tahunan dibebankan pada bulan "
    "ulang tahun kartu. Kenaikan limit dapat diajukan melalui call center setelah enam bulan "
    "pemakaian tanpa keterlambatan pembayaran."
)


def test_exact_duplicate_across_families_dropped(make_meta: MakeMeta) -> None:
    original = doc(make_meta("a.md", source_id="a", doc_family="a"), ("p", FAQ))
    copy = doc(make_meta("a (1).md", source_id="a_1", doc_family="a_1"), ("p", FAQ))
    result = drop_duplicate_documents([copy, original])
    assert [d.source.source_id for d in result.documents] == ["a"]
    entry = result.log[0]
    assert (entry.reason, entry.source_id, entry.duplicate_of_source) == (
        LogReason.EXACT_DUPLICATE,
        "a_1",
        "a",
    )


def test_near_duplicate_keeps_the_earliest(make_meta: MakeMeta) -> None:
    edited = FAQ.replace("call center", "call center 24 jam")
    first = make_meta("a.md", source_id="a", doc_family="a", last_updated=date(2023, 3, 1))
    later = make_meta("b.md", source_id="b", doc_family="b", last_updated=date(2023, 4, 1))
    result = drop_duplicate_documents([doc(later, ("p", edited)), doc(first, ("p", FAQ))])
    assert [d.source.source_id for d in result.documents] == ["a"]
    assert result.log[0].reason is LogReason.NEAR_DUPLICATE


def test_more_trusted_copy_is_kept(make_meta: MakeMeta) -> None:
    wiki = make_meta("w.md", source_id="w", doc_family="w", trust=3)
    policy = make_meta("p.md", source_id="p", doc_family="p", trust=1)
    result = drop_duplicate_documents([doc(wiki, ("x", FAQ)), doc(policy, ("x", FAQ))])
    assert [d.source.source_id for d in result.documents] == ["p"]


def test_versions_of_one_family_are_never_deduplicated(make_meta: MakeMeta) -> None:
    v1 = make_meta("v1.pdf", source_id="v1", doc_family="kebijakan", version="1")
    v2 = make_meta("v2.pdf", source_id="v2", doc_family="kebijakan", version="2")
    result = drop_duplicate_documents([doc(v1, ("p", FAQ)), doc(v2, ("p", FAQ))])
    assert len(result.documents) == 2 and result.log == []


def test_unrelated_documents_kept(make_meta: MakeMeta) -> None:
    a = doc(make_meta("a.md", source_id="a", doc_family="a"), ("p", FAQ))
    b = doc(
        make_meta("b.md", source_id="b", doc_family="b"),
        ("p", "Cuti tahunan dua belas hari kerja."),
    )
    assert len(drop_duplicate_documents([a, b]).documents) == 2


def test_duplicate_rows_dropped_with_kept_location(make_meta: MakeMeta) -> None:
    rows = doc(
        make_meta("t.xlsx"),
        ("row 2", "K: A"),
        ("row 3", "K: A"),
        ("row 4", "K: B"),
        fields=[{"K": "A"}, {"K": "A"}, {"K": "B"}],
    )
    result = drop_duplicate_rows([rows])
    assert [p.location for p in result.documents[0].parts] == ["row 2", "row 4"]
    assert (result.log[0].location, result.log[0].duplicate_of_location) == ("row 3", "row 2")


# ---------- expiry ----------


def test_expired_rows_dropped_and_last_day_kept(make_meta: MakeMeta) -> None:
    promos = doc(
        make_meta("p.csv"),
        ("row 2", "lama"),
        ("row 3", "hari terakhir"),
        ("row 4", "berjalan"),
        fields=[
            {"valid_until": "2026-11-30"},
            {"valid_until": "2026-12-01"},
            {"valid_until": "2027-01-31"},
        ],
    )
    result = drop_expired([promos], date(2026, 12, 1))
    assert [p.location for p in result.documents[0].parts] == ["row 3", "row 4"]
    assert [(e.reason, e.location) for e in result.log] == [(LogReason.EXPIRED, "row 2")]


def test_expired_source_dropped_entirely(make_meta: MakeMeta) -> None:
    old = doc(make_meta("x.md", valid_until=date(2025, 1, 1)), ("p", "isi"))
    result = drop_expired([old], date(2026, 12, 1))
    assert result.documents == [] and result.log[0].location == "whole file"


def test_malformed_valid_until_fails_loudly(make_meta: MakeMeta) -> None:
    bad = doc(make_meta("p.csv"), ("row 2", "x"), fields=[{"valid_until": "31/12/2026"}])
    with pytest.raises(ValueError):
        drop_expired([bad], date(2026, 12, 1))
