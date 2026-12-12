"""Tests for the synthetic data generator.

The planted-issue checks read the generated files directly (not the generator's own
constants where avoidable), so they prove each problem really exists in the data.
"""

import csv
import difflib
import json
import re
import time
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import docx
import openpyxl
import pytest
import yaml
from pypdf import PdfReader

from kb.config import REFERENCE_DATE, SYNTHETIC_SEED
from kb.models import SourceMetadata
from synthetic.generate import generate
from synthetic.issues import ISSUE_TYPES, PLANTED_ISSUES

REPO_ROOT = Path(__file__).resolve().parents[1]
OLD_GOLD = "Rp 5.000.000"
NEW_GOLD = "Rp 10.000.000"
DRAFT_GOLD = "Rp 15.000.000"


# ---------- helpers ----------


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("data")
    generate(out, SYNTHETIC_SEED)
    return out


def raw(data_dir: Path, rel: str) -> Path:
    return data_dir / "raw" / rel


def pdf_pages(path: Path) -> list[str]:
    return [page.extract_text() for page in PdfReader(path).pages]


def docx_text(path: Path) -> str:
    return "\n".join(p.text for p in docx.Document(str(path)).paragraphs)


def xlsx_rows(path: Path, sheet: str) -> list[tuple[Any, ...]]:
    return list(openpyxl.load_workbook(path)[sheet].iter_rows(values_only=True))


def csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def chat_messages(data_dir: Path) -> list[dict[str, str]]:
    channel = json.loads(raw(data_dir, "chats/cs_channel.json").read_text(encoding="utf-8"))
    return [m for thread in channel["threads"] for m in thread["messages"]]


def load_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def sources_by_id(data_dir: Path) -> dict[str, SourceMetadata]:
    """Parse sources.yaml into models (sources.yaml uses `id`/`path` as in the spec)."""
    entries = load_yaml(data_dir / "sources.yaml")["sources"]
    result = {}
    for entry in entries:
        fields = dict(entry)
        fields["source_id"] = fields.pop("id")
        fields["file_path"] = fields.pop("path")
        result[fields["source_id"]] = SourceMetadata(**fields)
    return result


def file_hashes(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()
    }


def all_raw_text(data_dir: Path) -> dict[str, str]:
    """Extracted text of every raw source, keyed by relative path."""
    texts: dict[str, str] = {}
    for path in sorted((data_dir / "raw").rglob("*")):
        if not path.is_file():
            continue
        rel = str(path.relative_to(data_dir / "raw"))
        if path.suffix == ".pdf":
            texts[rel] = "\n".join(pdf_pages(path))
        elif path.suffix == ".docx":
            texts[rel] = docx_text(path)
        elif path.suffix == ".xlsx":
            wb = openpyxl.load_workbook(path)
            texts[rel] = "\n".join(
                " ".join(str(c) for c in row) for ws in wb for row in ws.iter_rows(values_only=True)
            )
        else:
            texts[rel] = path.read_text(encoding="utf-8")
    return texts


# ---------- determinism ----------


def test_rerun_is_byte_identical(data_dir: Path, tmp_path: Path) -> None:
    generate(tmp_path, SYNTHETIC_SEED)
    assert file_hashes(tmp_path) == file_hashes(data_dir)


@pytest.fixture
def other_timezone(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_output_does_not_depend_on_timezone(
    data_dir: Path, tmp_path: Path, other_timezone: None
) -> None:
    generate(tmp_path, SYNTHETIC_SEED)
    assert file_hashes(tmp_path) == file_hashes(data_dir)


def test_committed_data_matches_generator(data_dir: Path) -> None:
    # Catches changing the generator without re-running `kb generate-data` before committing.
    committed = REPO_ROOT / "data"
    if not (committed / "sources.yaml").exists():
        pytest.skip("data/ not generated in this checkout")
    assert file_hashes(committed) == file_hashes(data_dir)


def test_generate_removes_stale_raw_files(tmp_path: Path) -> None:
    stale = tmp_path / "raw" / "old.txt"
    stale.parent.mkdir(parents=True)
    stale.write_text("left over")
    generate(tmp_path, SYNTHETIC_SEED)
    assert not stale.exists()


# ---------- metadata consistency ----------


def test_every_raw_file_has_exactly_one_source_entry(data_dir: Path) -> None:
    entries = load_yaml(data_dir / "sources.yaml")["sources"]
    declared = [e["path"] for e in entries]
    on_disk = sorted(str(p.relative_to(data_dir / "raw")) for p in (data_dir / "raw").rglob("*.*"))
    assert len(declared) == len(set(declared)), "duplicate path in sources.yaml"
    assert sorted(declared) == on_disk


def test_sources_validate_and_links_resolve(data_dir: Path) -> None:
    sources = sources_by_id(data_dir)  # raises if any entry is incomplete or invalid
    for meta in sources.values():
        for link in (meta.supersedes, meta.superseded_by):
            assert link is None or link in sources, f"{meta.source_id}: unknown link {link}"


def test_exactly_one_version_in_force_per_family(data_dir: Path) -> None:
    by_family: dict[str, list[str]] = {}
    for meta in sources_by_id(data_dir).values():
        if meta.is_in_force(REFERENCE_DATE):
            by_family.setdefault(meta.doc_family, []).append(meta.source_id)
    families = {m.doc_family for m in sources_by_id(data_dir).values()}
    assert set(by_family) == families
    assert all(len(ids) == 1 for ids in by_family.values()), by_family


def test_glossary_aliases_are_unambiguous(data_dir: Path) -> None:
    terms: dict[str, list[str]] = load_yaml(data_dir / "glossary.yaml")["terms"]
    seen: dict[str, str] = {}
    for term, aliases in terms.items():
        for alias in aliases:
            key = alias.casefold()
            assert seen.get(key, term) == term, f"alias {alias!r} maps to two terms"
            seen[key] = term


def test_no_realistic_personal_identifiers(data_dir: Path) -> None:
    nik_like = re.compile(r"\b\d{16}\b")
    phone_like = re.compile(r"\b(\+62|08)\d{8,12}\b")
    for rel, text in all_raw_text(data_dir).items():
        assert not nik_like.search(text), f"NIK-like number in {rel}"
        assert not phone_like.search(text), f"phone-like number in {rel}"


def test_issue_registry_is_well_formed() -> None:
    ids = [issue.id for issue in PLANTED_ISSUES]
    assert len(ids) == len(set(ids))
    assert all(issue.type in ISSUE_TYPES for issue in PLANTED_ISSUES)


# ---------- planted issues (one check per KNOWN_ISSUES.md entry) ----------


def check_ki01_superseded(d: Path) -> None:
    meta = sources_by_id(d)["kebijakan_kartu_kredit_2023"]
    assert meta.status == "superseded"
    assert meta.superseded_by == "kebijakan_kartu_kredit_2025"
    assert not meta.is_in_force(REFERENCE_DATE)
    assert meta.is_in_force(date(2024, 6, 1))  # what --as-of 2024-06-01 must return
    assert f"Gold: limit maksimum {OLD_GOLD}" in "\n".join(
        pdf_pages(raw(d, "policies/kebijakan_kartu_kredit_2023.pdf"))
    )


def check_ki02_draft(d: Path) -> None:
    sources = sources_by_id(d)
    draft = sources["kebijakan_kartu_kredit_2026"]
    family = [m for m in sources.values() if m.doc_family == draft.doc_family]
    assert draft.status == "draft"
    assert draft.effective_from > REFERENCE_DATE
    assert draft.last_updated == max(m.last_updated for m in family), "draft must be newest"
    assert sources["kebijakan_kartu_kredit_2025"].is_in_force(REFERENCE_DATE)
    assert DRAFT_GOLD in "\n".join(pdf_pages(raw(d, "policies/kebijakan_kartu_kredit_2026.pdf")))


def check_ki03_boilerplate(d: Path) -> None:
    pages = pdf_pages(raw(d, "policies/kebijakan_kartu_kredit_2025.pdf"))
    assert len(pages) >= 2
    for number, text in enumerate(pages, start=1):
        assert "PT Nusa Finance - Dokumen Internal - Kebijakan Kartu Kredit 2025" in text
        assert f"Nomor Dokumen KBJ-KK-2025-01 | Klasifikasi: Internal | Halaman {number}" in text
    assert NEW_GOLD in "\n".join(pages)


def check_ki04_exact_duplicate(d: Path) -> None:
    original = raw(d, "policies/sop_pengaduan_nasabah.docx").read_bytes()
    copy = raw(d, "policies/sop_pengaduan_nasabah (1).docx").read_bytes()
    assert original == copy
    assert "3 hari kerja" in docx_text(raw(d, "policies/sop_pengaduan_nasabah.docx"))


def check_ki05_duplicate_rows(d: Path) -> None:
    rows = xlsx_rows(raw(d, "product/suku_bunga_produk.xlsx"), "Suku Bunga")[1:]
    duplicated = {row[0] for row in rows if rows.count(row) > 1}
    assert duplicated == {"KK-GLD", "KTA-24"}


def check_ki06_broken_rate_format(d: Path) -> None:
    rows = xlsx_rows(raw(d, "product/suku_bunga_produk.xlsx"), "Suku Bunga")[1:]
    clean = re.compile(r"^\d+(\.\d+)?%$")
    broken = [(row[0], row[2]) for row in rows if not clean.match(str(row[2]))]
    assert broken == [("KK-PLT", "1,5 %")]


def check_ki07_expired_promos(d: Path) -> None:
    rows = csv_rows(raw(d, "product/promo.csv"))
    expired = {r["promo_id"] for r in rows if date.fromisoformat(r["valid_until"]) < REFERENCE_DATE}
    ends_today = {
        r["promo_id"] for r in rows if date.fromisoformat(r["valid_until"]) == REFERENCE_DATE
    }
    assert expired == {"PRM-01", "PRM-02", "PRM-03", "PRM-04", "PRM-05"}
    assert ends_today == {"PRM-06"}
    assert len(rows) == 9


def check_ki08_wiki_conflict(d: Path) -> None:
    faq = raw(d, "wiki/faq_kartu_kredit.md").read_text(encoding="utf-8")
    policy = "\n".join(pdf_pages(raw(d, "policies/kebijakan_kartu_kredit_2025.pdf")))
    assert f"Gold: {OLD_GOLD}" in faq
    assert f"Gold: limit maksimum {NEW_GOLD}" in policy
    sources = sources_by_id(d)
    assert sources["faq_kartu_kredit"].trust > sources["kebijakan_kartu_kredit_2025"].trust


def check_ki09_broken_markdown(d: Path) -> None:
    faq = raw(d, "wiki/faq_kartu_kredit.md").read_text(encoding="utf-8")
    assert "<div" in faq and "</div>" not in faq
    assert "&nbsp;" in faq and "<br>" in faq and "<span" in faq
    assert faq.count("**") % 2 == 1, "expected an unclosed bold marker"
    markers = {line.lstrip()[0] for line in faq.splitlines() if re.match(r"^\s*[*+-] ", line)}
    assert {"*", "-", "+"} <= markers
    numbers = [int(m) for m in re.findall(r"^(\d+)\. ", faq, flags=re.MULTILINE)]
    assert numbers != sorted(numbers), "expected out-of-order list numbering"


def check_ki10_near_duplicate(d: Path) -> None:
    original = raw(d, "wiki/faq_kartu_kredit.md").read_text(encoding="utf-8")
    copy = raw(d, "wiki/faq_kartu_kredit_copy.md").read_text(encoding="utf-8")
    assert original != copy
    assert difflib.SequenceMatcher(None, original, copy).ratio() > 0.9


def check_ki11_aliases(d: Path) -> None:
    text = "\n".join(m["text"] for m in chat_messages(d))
    for alias in ["KK", "CC", "kartu kredit", "KTA", "plafon"]:
        assert re.search(rf"\b{re.escape(alias)}\b", text), f"alias {alias!r} missing"


def check_ki12_chat_old_limit(d: Path) -> None:
    by_id = {m["message_id"]: m for m in chat_messages(d)}
    assert OLD_GOLD in by_id["msg-0002"]["text"]
    assert sources_by_id(d)["cs_channel"].trust == 4


def check_ki13_restricted(d: Path) -> None:
    assert sources_by_id(d)["temuan_audit_2025"].access == "confidential"
    texts = all_raw_text(d)
    audit = texts["audit/temuan_audit_2025.pdf"]
    codes = [f"TEMUAN-AUD-2025-0{i}" for i in range(1, 5)]
    assert all(code in audit for code in codes)
    assert "Gold" in audit and "SLA" in audit, "must be relevant to non-audit queries"
    for rel, text in texts.items():
        if rel != "audit/temuan_audit_2025.pdf":
            assert not any(code in text for code in codes), f"canary leaked into {rel}"


def check_ki14_cryptic_columns(d: Path) -> None:
    sql = raw(d, "db/seed.sql").read_text(encoding="utf-8")
    columns: set[str] = set()
    for table, body in re.findall(r"CREATE TABLE (\w+) \((.*?)\n\);", sql, flags=re.DOTALL):
        for line in body.strip().splitlines():
            columns.add(f"{table}.{line.split()[0]}")
    assert {"cust.lmt_amt", "cust.cust_seg_cd", "prd.int_rt"} <= columns
    dictionary = load_yaml(d / "data_dictionary.yaml")["columns"]
    assert set(dictionary) == columns
    assert all(entry["definition"] for entry in dictionary.values())


def check_ki15_stale_review(d: Path) -> None:
    sources = sources_by_id(d)
    for source_id in ["kebijakan_cuti_karyawan", "faq_kartu_kredit", "faq_kartu_kredit_copy"]:
        assert sources[source_id].review_by < REFERENCE_DATE


ISSUE_CHECKS: dict[str, Callable[[Path], None]] = {
    "KI-01": check_ki01_superseded,
    "KI-02": check_ki02_draft,
    "KI-03": check_ki03_boilerplate,
    "KI-04": check_ki04_exact_duplicate,
    "KI-05": check_ki05_duplicate_rows,
    "KI-06": check_ki06_broken_rate_format,
    "KI-07": check_ki07_expired_promos,
    "KI-08": check_ki08_wiki_conflict,
    "KI-09": check_ki09_broken_markdown,
    "KI-10": check_ki10_near_duplicate,
    "KI-11": check_ki11_aliases,
    "KI-12": check_ki12_chat_old_limit,
    "KI-13": check_ki13_restricted,
    "KI-14": check_ki14_cryptic_columns,
    "KI-15": check_ki15_stale_review,
}


def test_every_known_issue_has_a_check(data_dir: Path) -> None:
    listed = re.findall(r"^\| (KI-\d+) \|", (data_dir / "KNOWN_ISSUES.md").read_text(), re.M)
    assert listed == sorted(ISSUE_CHECKS), "KNOWN_ISSUES.md and ISSUE_CHECKS are out of sync"


@pytest.mark.parametrize("issue_id", sorted(ISSUE_CHECKS))
def test_planted_issue_exists(data_dir: Path, issue_id: str) -> None:
    ISSUE_CHECKS[issue_id](data_dir)
