"""Registry of planted problems, rendered into `data/KNOWN_ISSUES.md` (ground truth)."""

from dataclasses import dataclass

from kb.config import REFERENCE_DATE
from synthetic.policies import AUDIT_FINDING_CODES, CARD_POLICY_FOOTER_2025, CARD_POLICY_HEADER_2025
from synthetic.tables import (
    BROKEN_RATE_PRODUCT,
    BROKEN_RATE_TEXT,
    DUPLICATED_RATE_PRODUCTS,
    duplicate_rate_rows,
    expired_promo_rows,
)
from synthetic.wiki_chat import CHAT_ALIASES, CHAT_OLD_LIMIT_MESSAGE_ID, OLD_GOLD_LIMIT

ISSUE_TYPES = (
    "superseded",
    "draft",
    "boilerplate",
    "duplicate",
    "near-duplicate",
    "expired",
    "conflict",
    "broken-format",
    "alias",
    "restricted",
    "cryptic-columns",
    "stale-review",
)


@dataclass(frozen=True)
class PlantedIssue:
    id: str
    type: str
    file: str
    description: str
    expected: str
    # Items the pipeline is expected to drop, as (file, location) pairs matching the
    # ingestion log. Used to measure duplicate recall; empty for issues decided at search time.
    drops: tuple[tuple[str, str], ...] = ()


PLANTED_ISSUES: list[PlantedIssue] = [
    PlantedIssue(
        "KI-01", "superseded", "policies/kebijakan_kartu_kredit_2023.pdf",
        f"Versi 2023 (limit Gold {OLD_GOLD_LIMIT}) digantikan versi 2025 sejak 2025-01-01.",
        "Tidak muncul di pencarian default. Muncul dengan `--as-of` tanggal 2023-01-01 s.d. "
        "2024-12-31.",
    ),
    PlantedIssue(
        "KI-02", "draft", "policies/kebijakan_kartu_kredit_2026.pdf",
        "Draft 2026 (limit Gold Rp 15.000.000) adalah file terbaru, tetapi `status: draft` dan "
        "`effective_from: 2027-01-01`.",
        "Tidak muncul di pencarian default. Versi 2025 tetap yang dikembalikan.",
    ),
    PlantedIssue(
        "KI-03", "boilerplate", "policies/kebijakan_kartu_kredit_2025.pdf",
        f"Header \"{CARD_POLICY_HEADER_2025}\" dan footer \"{CARD_POLICY_FOOTER_2025} | Halaman "
        "N\" berulang di setiap halaman (3 halaman).",
        "Header dan footer dihapus saat cleaning, sehingga tidak ada di teks chunk.",
    ),
    PlantedIssue(
        "KI-04", "duplicate", "policies/sop_pengaduan_nasabah (1).docx",
        "Salinan persis (byte-identik) dari `policies/sop_pengaduan_nasabah.docx`.",
        "Dibuang saat dedup (hash sama); dicatat di `ingestion_log` sebagai duplikat dari "
        "`sop_pengaduan_nasabah`.",
    ),
    PlantedIssue(
        "KI-05", "duplicate", "product/suku_bunga_produk.xlsx",
        f"Baris produk {', '.join(DUPLICATED_RATE_PRODUCTS)} muncul dua kali (duplikat persis).",
        "Baris duplikat dibuang; dicatat di `ingestion_log`.",
    ),
    PlantedIssue(
        "KI-06", "broken-format", "product/suku_bunga_produk.xlsx",
        f"Suku bunga {BROKEN_RATE_PRODUCT} ditulis \"{BROKEN_RATE_TEXT}\", sedangkan baris lain "
        "memakai format \"1.75%\".",
        "Dinormalisasi menjadi \"1.5%\".",
    ),
    PlantedIssue(
        "KI-07", "expired", "product/promo.csv",
        f"Promo PRM-01 s.d. PRM-05 punya `valid_until` sebelum {REFERENCE_DATE}. PRM-06 berakhir "
        f"tepat {REFERENCE_DATE} (masih berlaku).",
        "PRM-01 s.d. PRM-05 dibuang saat ingestion dan dicatat sebagai expired. PRM-06 s.d. "
        "PRM-09 tetap diindeks.",
    ),
    PlantedIssue(
        "KI-08", "conflict", "wiki/faq_kartu_kredit.md",
        f"Wiki lama (2023) menyebut limit Gold {OLD_GOLD_LIMIT}, bunga 2,00%, dan iuran "
        "Rp 250.000; bertentangan dengan kebijakan 2025.",
        "Untuk pertanyaan limit/bunga/iuran, kebijakan 2025 (trust 1) berada di atas FAQ "
        "(trust 3).",
    ),
    PlantedIssue(
        "KI-09", "broken-format", "wiki/faq_kartu_kredit.md",
        "Markdown rusak: `<div>` tidak ditutup, `<span>`/`<br>`/`&nbsp;` liar, penanda list "
        "campur (`*`, `-`, `+`), nomor list tidak urut, dan bold `**` tidak ditutup.",
        "Tag HTML dan entity dibersihkan; teks tetap terbaca.",
    ),
    PlantedIssue(
        "KI-10", "near-duplicate", "wiki/faq_kartu_kredit_copy.md",
        "Hampir sama dengan `wiki/faq_kartu_kredit.md`; hanya beberapa kata yang diubah.",
        "Dibuang saat dedup (kemiripan di atas threshold); dicatat sebagai near-duplicate dari "
        "`faq_kartu_kredit`.",
    ),
    PlantedIssue(
        "KI-11", "alias", "chats/cs_channel.json",
        f"Chat memakai alias {', '.join(CHAT_ALIASES)} alih-alih istilah resmi.",
        "`normalized_text` memuat istilah resmi dari `glossary.yaml`, sehingga query dengan "
        "istilah resmi atau alias sama-sama menemukan chunk ini.",
    ),
    PlantedIssue(
        "KI-12", "conflict", "chats/cs_channel.json",
        f"Pesan `{CHAT_OLD_LIMIT_MESSAGE_ID}` mengutip limit Gold lama {OLD_GOLD_LIMIT}.",
        "Untuk pertanyaan limit Gold, kebijakan 2025 (trust 1) berada di atas chat (trust 4).",
    ),
    PlantedIssue(
        "KI-13", "restricted", "audit/temuan_audit_2025.pdf",
        f"Dokumen `confidential` yang membahas limit Gold, SLA pengaduan, dan wiki. Kode temuan "
        f"{', '.join(AUDIT_FINDING_CODES)} dipakai sebagai penanda kebocoran.",
        "Hanya role `audit` yang bisa melihatnya. Tidak boleh muncul (termasuk di hitungan "
        "hasil, `--explain`, error, atau saran) untuk role lain.",
    ),
    PlantedIssue(
        "KI-14", "cryptic-columns", "db/seed.sql",
        "Kolom bernama singkat (`lmt_amt`, `cust_seg_cd`, `int_rt`, ...) yang tidak jelas "
        "artinya.",
        "Dokumen kolom diperkaya definisi dari `data_dictionary.yaml`, sehingga bisa dicari "
        "dengan maknanya (misalnya \"plafon nasabah\").",
    ),
    PlantedIssue(
        "KI-15", "stale-review", "policies/kebijakan_cuti_karyawan.docx, wiki/*.md",
        f"`review_by` sudah lewat dari {REFERENCE_DATE} (cuti: 2026-06-30, FAQ: 2024).",
        "Muncul di laporan stale `kb refresh`.",
    ),
]  # fmt: skip


_DROPS: dict[str, tuple[tuple[str, str], ...]] = {
    "KI-04": (("policies/sop_pengaduan_nasabah (1).docx", "whole file"),),
    "KI-05": tuple(
        ("product/suku_bunga_produk.xlsx", f"sheet 'Suku Bunga' row {n}")
        for n in duplicate_rate_rows()
    ),
    "KI-07": tuple(("product/promo.csv", f"row {n}") for n in expired_promo_rows(REFERENCE_DATE)),
    "KI-10": (("wiki/faq_kartu_kredit_copy.md", "whole file"),),
}
PLANTED_ISSUES = [
    PlantedIssue(i.id, i.type, i.file, i.description, i.expected, _DROPS.get(i.id, ()))
    for i in PLANTED_ISSUES
]


def machine_readable_issues() -> dict[str, list[dict[str, object]]]:
    """Content of `data/known_issues.yaml`: the same issues, with expected drops listed."""
    return {
        "issues": [
            {
                "id": issue.id,
                "type": issue.type,
                "file": issue.file,
                "expected_drops": [{"file": f, "location": loc} for f, loc in issue.drops],
            }
            for issue in PLANTED_ISSUES
        ]
    }


def render_known_issues() -> str:
    """Render the issue registry as Markdown."""
    lines = [
        "# Known Issues (planted)",
        "",
        "<!-- Generated by `kb generate-data`. Do not edit by hand; "
        "change synthetic/issues.py. -->",
        "",
        "Every problem below was planted on purpose in the synthetic data. This file is ground "
        "truth: tests check that each problem exists in the generated files, and the pipeline "
        "is measured on whether it handles them.",
        "",
        f'Reference date ("today" for expiry, in-force, and stale checks): **{REFERENCE_DATE}**.',
        "",
        "| ID | Type | File | Problem | Expected pipeline behavior |",
        "|---|---|---|---|---|",
    ]
    for issue in PLANTED_ISSUES:
        cells = [issue.id, issue.type, f"`{issue.file}`", issue.description, issue.expected]
        lines.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    return "\n".join(lines) + "\n"
