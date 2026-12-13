"""Tabular synthetic sources: Excel sheets, the promo CSV, and the SQL seed."""

import random
from datetime import date, timedelta

from synthetic.writers import SheetSpec

RATES_OWNER = "Kepala Divisi Produk"
RATES_HEADER = ["Kode Produk", "Nama Produk", "Suku Bunga", "Satuan", "Berlaku Sejak"]

# (code, name, rate as clean text, unit). The SQL `prd` table uses the same values.
PRODUCTS: list[tuple[str, str, str, str]] = [
    ("KK-CLS", "Kartu Kredit Classic", "1.75", "per bulan"),
    ("KK-GLD", "Kartu Kredit Gold", "1.75", "per bulan"),
    ("KK-PLT", "Kartu Kredit Platinum", "1.5", "per bulan"),
    ("KTA-12", "Kredit Tanpa Agunan tenor 12 bulan", "1.2", "per bulan"),
    ("KTA-24", "Kredit Tanpa Agunan tenor 24 bulan", "1.1", "per bulan"),
    ("KTA-36", "Kredit Tanpa Agunan tenor 36 bulan", "1.0", "per bulan"),
    ("TAB-REG", "Tabungan Reguler", "1.0", "per tahun"),
    ("TAB-BJK", "Tabungan Berjangka", "3.5", "per tahun"),
]
BROKEN_RATE_PRODUCT = "KK-PLT"
BROKEN_RATE_TEXT = "1,5 %"  # same value as "1.5%", written with a comma and a space
DUPLICATED_RATE_PRODUCTS = ["KK-GLD", "KTA-24"]


def interest_rate_sheet() -> SheetSpec:
    """Interest rate table with planted duplicate rows and one badly formatted rate."""
    rows: list[list[object]] = []
    for code, name, rate, unit in PRODUCTS:
        rate_text = BROKEN_RATE_TEXT if code == BROKEN_RATE_PRODUCT else f"{rate}%"
        row: list[object] = [code, name, rate_text, unit, "2025-01-01"]
        rows.append(row)
        if code in DUPLICATED_RATE_PRODUCTS:
            rows.append(list(row))  # exact duplicate, e.g. from a copy-paste
    return SheetSpec("Suku Bunga", RATES_HEADER, rows)


def duplicate_rate_rows() -> list[int]:
    """Excel row numbers (header = row 1) of rows that repeat the row above them."""
    rows = interest_rate_sheet().rows
    return [i + 2 for i in range(1, len(rows)) if rows[i] == rows[i - 1]]


SCORING_OWNER = "Kepala Divisi Risiko Kredit"


def scoring_sheets() -> list[SheetSpec]:
    """Credit score matrix used to decide approvals and card type."""
    matrix = SheetSpec(
        "Matriks Skor",
        ["Skor Minimum", "Skor Maksimum", "Kategori Risiko", "Keputusan", "Kartu Maksimum"],
        [
            [750, 850, "Sangat Rendah", "Disetujui otomatis", "Platinum"],
            [680, 749, "Rendah", "Disetujui otomatis", "Gold"],
            [620, 679, "Sedang", "Disetujui dengan verifikasi penghasilan", "Classic"],
            [550, 619, "Tinggi", "Review manual oleh analis risiko", "Classic"],
            [300, 549, "Sangat Tinggi", "Ditolak", "-"],
        ],
    )
    notes = SheetSpec(
        "Catatan",
        ["No", "Catatan"],
        [
            [1, "Skor kredit dihitung dari riwayat pembayaran, rasio utang, dan lama hubungan."],
            [2, "Pemohon dengan tunggakan aktif di atas 90 hari langsung ditolak."],
            [3, "Matriks ditinjau ulang setiap 6 bulan oleh Divisi Risiko Kredit."],
        ],
    )
    return [matrix, notes]


PROMO_HEADER = ["promo_id", "nama_promo", "produk", "deskripsi", "berlaku_mulai", "valid_until"]

# (id, name, product code, description, start, valid_until).
# Relative to REFERENCE_DATE 2026-12-01: PRM-01..05 have expired, PRM-06 ends today (still
# valid), PRM-07..09 are running.
PROMOS: list[tuple[str, str, str, str, date, date]] = [
    ("PRM-01", "Diskon Iuran Tahunan Kartu Gold", "KK-GLD",
     "Gratis iuran tahunan tahun pertama untuk Kartu Kredit Gold baru.",
     date(2025, 1, 1), date(2025, 12, 31)),
    ("PRM-02", "Cashback 10% Supermarket", "KK-GLD",
     "Cashback 10% maksimal Rp 100.000 per bulan untuk belanja di supermarket.",
     date(2026, 1, 1), date(2026, 6, 30)),
    ("PRM-03", "Bunga Spesial KTA Lebaran", "KTA-24",
     "Suku bunga KTA tenor 24 bulan 0,9% per bulan untuk pengajuan selama periode promo.",
     date(2026, 3, 1), date(2026, 8, 31)),
    ("PRM-04", "Cicilan 0% Elektronik", "KK-PLT",
     "Cicilan 0% tenor 12 bulan untuk pembelian elektronik di merchant rekanan.",
     date(2026, 7, 1), date(2026, 10, 31)),
    ("PRM-05", "Bonus Saldo Tabungan Baru", "TAB-REG",
     "Bonus saldo Rp 50.000 untuk pembukaan Tabungan Reguler dengan setoran awal Rp 1.000.000.",
     date(2026, 9, 1), date(2026, 11, 30)),
    ("PRM-06", "Cashback 5% Belanja Online", "KK-CLS",
     "Cashback 5% maksimal Rp 50.000 per transaksi belanja online.",
     date(2026, 10, 1), date(2026, 12, 1)),
    ("PRM-07", "Cashback 5% Supermarket Akhir Tahun", "KK-GLD",
     "Cashback 5% maksimal Rp 75.000 per bulan untuk belanja di supermarket.",
     date(2026, 11, 1), date(2026, 12, 31)),
    ("PRM-08", "Bunga Spesial KTA Awal Tahun", "KTA-12",
     "Suku bunga KTA tenor 12 bulan 1,0% per bulan untuk pengajuan selama periode promo.",
     date(2026, 11, 15), date(2027, 3, 31)),
    ("PRM-09", "Cicilan 0% Pendidikan", "KK-PLT",
     "Cicilan 0% tenor 6 bulan untuk pembayaran biaya pendidikan.",
     date(2026, 11, 1), date(2027, 6, 30)),
]  # fmt: skip


def expired_promo_rows(reference: date) -> list[int]:
    """CSV line numbers (header = line 1) of promotions that ended before `reference`."""
    return [i + 2 for i, promo in enumerate(PROMOS) if promo[5] < reference]


def promo_rows() -> list[list[str]]:
    """Promo CSV rows as strings, dates in ISO format."""
    return [
        [pid, name, product, desc, start.isoformat(), end.isoformat()]
        for pid, name, product, desc, start, end in PROMOS
    ]


SEGMENTS = {"CLS": 3_000_000, "GLD": 10_000_000, "PLT": 25_000_000}  # max limit per segment


def seed_sql(seed: int) -> str:
    """SQL that creates and fills the `cust`, `prd`, and `txn` tables with synthetic rows."""
    rng = random.Random(seed)
    lines = [
        "-- Synthetic data for a fictional company. Generated by `kb generate-data`.",
        "DROP TABLE IF EXISTS txn;",
        "DROP TABLE IF EXISTS cust;",
        "DROP TABLE IF EXISTS prd;",
        "",
        "CREATE TABLE prd (",
        "    prd_cd VARCHAR(10) PRIMARY KEY,",
        "    prd_nm VARCHAR(100) NOT NULL,",
        "    int_rt NUMERIC(5, 2) NOT NULL",
        ");",
        "",
        "CREATE TABLE cust (",
        "    cust_id VARCHAR(10) PRIMARY KEY,",
        "    cust_seg_cd CHAR(3) NOT NULL,",
        "    lmt_amt NUMERIC(14, 0) NOT NULL,",
        "    open_dt DATE NOT NULL",
        ");",
        "",
        "CREATE TABLE txn (",
        "    txn_id VARCHAR(10) PRIMARY KEY,",
        "    cust_id VARCHAR(10) NOT NULL REFERENCES cust (cust_id),",
        "    txn_amt NUMERIC(14, 0) NOT NULL,",
        "    txn_dt DATE NOT NULL",
        ");",
        "",
    ]
    for code, name, rate, _unit in PRODUCTS:
        lines.append(f"INSERT INTO prd VALUES ('{code}', '{name}', {rate});")
    lines.append("")

    customer_ids = [f"C{i:04d}" for i in range(1, 21)]
    for cust_id in customer_ids:
        segment = rng.choice(list(SEGMENTS))
        limit = rng.randrange(1_000_000, SEGMENTS[segment] + 1, 500_000)
        opened = date(2021, 1, 1) + timedelta(days=rng.randrange(0, 5 * 365))
        lines.append(f"INSERT INTO cust VALUES ('{cust_id}', '{segment}', {limit}, '{opened}');")
    lines.append("")

    for i in range(1, 41):
        cust_id = rng.choice(customer_ids)
        amount = rng.randrange(50_000, 5_000_001, 25_000)
        txn_date = date(2026, 1, 1) + timedelta(days=rng.randrange(0, 330))
        lines.append(f"INSERT INTO txn VALUES ('T{i:05d}', '{cust_id}', {amount}, '{txn_date}');")
    return "\n".join(lines) + "\n"
