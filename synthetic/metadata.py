"""Contents of `sources.yaml`, `glossary.yaml`, and `data_dictionary.yaml`."""

from datetime import date
from typing import Any

from synthetic.policies import (
    AUDIT_OWNER,
    CARD_POLICY_OWNER,
    COMPLAINT_SOP_OWNER,
    LEAVE_POLICY_OWNER,
)
from synthetic.tables import RATES_OWNER, SCORING_OWNER
from synthetic.wiki_chat import CHAT_OWNER, WIKI_OWNER

CARD_FAMILY = "kebijakan_kartu_kredit"


def _source(
    id: str,
    path: str,
    *,
    owner: str,
    team: str,
    access: str,
    trust: int,
    version: str,
    effective_from: date,
    last_updated: date,
    review_by: date,
    doc_family: str | None = None,
    status: str = "active",
    effective_to: date | None = None,
    supersedes: str | None = None,
    superseded_by: str | None = None,
    valid_until: date | None = None,
) -> dict[str, Any]:
    # Every key is always written, nulls included, so the YAML is complete and explicit.
    return {
        "id": id,
        "path": path,
        "owner": owner,
        "team": team,
        "access": access,
        "trust": trust,
        "doc_family": doc_family or id,
        "version": version,
        "status": status,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "supersedes": supersedes,
        "superseded_by": superseded_by,
        "last_updated": last_updated,
        "review_by": review_by,
        "valid_until": valid_until,
    }


def sources() -> list[dict[str, Any]]:
    """One entry per file in `data/raw/`. Paths are relative to `data/raw/`."""
    card = {"owner": CARD_POLICY_OWNER, "team": "product", "access": "internal", "trust": 1}
    sop = {"owner": COMPLAINT_SOP_OWNER, "team": "cs", "access": "cs", "trust": 1}
    faq = {"owner": WIKI_OWNER, "team": "product", "access": "internal", "trust": 3}
    return [
        _source(
            "kebijakan_kartu_kredit_2023", "policies/kebijakan_kartu_kredit_2023.pdf", **card,
            doc_family=CARD_FAMILY, version="2023.1", status="superseded",
            effective_from=date(2023, 1, 1), effective_to=date(2024, 12, 31),
            superseded_by="kebijakan_kartu_kredit_2025",
            last_updated=date(2022, 12, 15), review_by=date(2023, 12, 31),
        ),
        _source(
            "kebijakan_kartu_kredit_2025", "policies/kebijakan_kartu_kredit_2025.pdf", **card,
            doc_family=CARD_FAMILY, version="2025.1",
            effective_from=date(2025, 1, 1), supersedes="kebijakan_kartu_kredit_2023",
            last_updated=date(2024, 12, 20), review_by=date(2027, 1, 31),
        ),
        _source(
            "kebijakan_kartu_kredit_2026", "policies/kebijakan_kartu_kredit_2026.pdf", **card,
            doc_family=CARD_FAMILY, version="2026.1", status="draft",
            effective_from=date(2027, 1, 1), supersedes="kebijakan_kartu_kredit_2025",
            last_updated=date(2026, 11, 15), review_by=date(2027, 1, 31),
        ),
        _source(
            "sop_pengaduan_nasabah", "policies/sop_pengaduan_nasabah.docx", **sop,
            version="2024.1", effective_from=date(2024, 7, 1),
            last_updated=date(2024, 6, 20), review_by=date(2027, 6, 30),
        ),
        _source(
            "sop_pengaduan_nasabah_1", "policies/sop_pengaduan_nasabah (1).docx", **sop,
            version="2024.1", effective_from=date(2024, 7, 1),
            last_updated=date(2024, 6, 20), review_by=date(2027, 6, 30),
        ),
        _source(
            "kebijakan_cuti_karyawan", "policies/kebijakan_cuti_karyawan.docx",
            owner=LEAVE_POLICY_OWNER, team="hr", access="hr", trust=1,
            version="2024.1", effective_from=date(2024, 1, 1),
            last_updated=date(2023, 12, 10), review_by=date(2026, 6, 30),
        ),
        _source(
            "temuan_audit_2025", "audit/temuan_audit_2025.pdf",
            owner=AUDIT_OWNER, team="audit", access="confidential", trust=1,
            version="2025.1", effective_from=date(2025, 7, 15),
            last_updated=date(2025, 7, 15), review_by=date(2027, 7, 15),
        ),
        _source(
            "matriks_skor_kredit", "risk/matriks_skor_kredit.xlsx",
            owner=SCORING_OWNER, team="risk", access="risk", trust=2,
            version="2026.2", effective_from=date(2026, 7, 1),
            last_updated=date(2026, 7, 1), review_by=date(2026, 12, 31),
        ),
        _source(
            "suku_bunga_produk", "product/suku_bunga_produk.xlsx",
            owner=RATES_OWNER, team="product", access="internal", trust=2,
            version="2025.1", effective_from=date(2025, 1, 1),
            last_updated=date(2025, 1, 5), review_by=date(2027, 1, 31),
        ),
        _source(
            "promo", "product/promo.csv",
            owner=RATES_OWNER, team="product", access="internal", trust=2,
            version="2026.11", effective_from=date(2026, 1, 1),
            last_updated=date(2026, 11, 15), review_by=date(2026, 12, 31),
        ),
        _source(
            "faq_kartu_kredit", "wiki/faq_kartu_kredit.md", **faq,
            version="2023.1", effective_from=date(2023, 3, 1),
            last_updated=date(2023, 3, 10), review_by=date(2024, 3, 10),
        ),
        _source(
            "faq_kartu_kredit_copy", "wiki/faq_kartu_kredit_copy.md", **faq,
            version="2023.1", effective_from=date(2023, 4, 1),
            last_updated=date(2023, 4, 2), review_by=date(2024, 4, 2),
        ),
        _source(
            "cs_channel", "chats/cs_channel.json",
            owner=CHAT_OWNER, team="cs", access="cs", trust=4,
            version="2026.11", effective_from=date(2026, 10, 1),
            last_updated=date(2026, 11, 28), review_by=date(2027, 2, 28),
        ),
        _source(
            "db_seed", "db/seed.sql",
            owner="Tim Data Risiko", team="risk", access="risk", trust=2,
            version="2026.11", effective_from=date(2026, 1, 1),
            last_updated=date(2026, 11, 30), review_by=date(2027, 5, 31),
        ),
    ]  # fmt: skip


GLOSSARY: dict[str, list[str]] = {
    "Kartu Kredit": ["KK", "CC", "credit card", "kartu kredit"],
    "Kartu Kredit Gold": ["KK Gold", "CC Gold", "kartu emas", "GLD"],
    "Kredit Tanpa Agunan": ["KTA", "pinjaman tanpa agunan"],
    "Limit Kredit": ["plafon", "limit", "lmt"],
    "Suku Bunga": ["bunga", "interest rate", "int_rt"],
    "Iuran Tahunan": ["annual fee", "biaya tahunan"],
    "Service Level Agreement": ["SLA", "batas waktu penyelesaian"],
    "Pengaduan": ["komplain", "complaint"],
    "Nasabah": ["customer", "pelanggan", "cust"],
}


def data_dictionary() -> dict[str, dict[str, str | None]]:
    """Plain-language meaning of every column in `db/seed.sql`."""

    def col(definition: str, unit: str | None, governed_by: str | None) -> dict[str, str | None]:
        return {"definition": definition, "unit": unit, "governed_by": governed_by}

    return {
        "cust.cust_id": col("Nomor identitas internal nasabah (sintetis).", None, None),
        "cust.cust_seg_cd": col(
            "Kode segmen kartu nasabah: CLS = Classic, GLD = Gold, PLT = Platinum.",
            None,
            CARD_FAMILY,
        ),
        "cust.lmt_amt": col(
            "Batas kredit (limit kredit) nasabah. Diatur oleh Kebijakan Kartu Kredit "
            "(versi berlaku).",
            "Rupiah",
            CARD_FAMILY,
        ),
        "cust.open_dt": col("Tanggal kartu atau rekening nasabah dibuka.", "tanggal", None),
        "prd.prd_cd": col("Kode produk, sama dengan Kode Produk di tabel suku bunga.", None, None),
        "prd.prd_nm": col("Nama produk.", None, None),
        "prd.int_rt": col(
            "Suku bunga produk dalam persen; per bulan untuk kartu kredit dan KTA, per tahun "
            "untuk tabungan.",
            "persen",
            "suku_bunga_produk",
        ),
        "txn.txn_id": col("Nomor transaksi.", None, None),
        "txn.cust_id": col("Nasabah pemilik transaksi, merujuk ke cust.cust_id.", None, None),
        "txn.txn_amt": col("Nilai transaksi.", "Rupiah", None),
        "txn.txn_dt": col("Tanggal transaksi.", "tanggal", None),
    }
