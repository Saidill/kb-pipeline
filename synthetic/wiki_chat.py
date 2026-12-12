"""Old wiki pages (Markdown) and CS chat threads (JSON), deliberately messy."""

from typing import Any

WIKI_OWNER = "Tim Wiki Produk"
OLD_GOLD_LIMIT = "Rp 5.000.000"

# Old wiki written in 2023 and never updated. Planted problems: outdated limits (conflicts
# with the 2025 policy), stray and unclosed HTML, an unclosed bold marker, a list with mixed
# markers and broken numbering, and HTML entities.
FAQ_KARTU_KREDIT = f"""# FAQ Kartu Kredit

<div class="faq-box">
_Terakhir diperbarui: Maret 2023_

## Berapa limit kartu kredit?

Limit maksimum per jenis kartu:

* Classic: Rp 2.000.000
- Gold: {OLD_GOLD_LIMIT}
+ Platinum: Rp 15.000.000

## Berapa iuran tahunan Kartu Gold?

Iuran tahunan Kartu Gold adalah Rp 250.000&nbsp;per tahun.<br>

## Bagaimana cara menaikkan limit?

1. Gunakan kartu minimal 6 bulan
3. Tidak ada keterlambatan pembayaran
2. Ajukan melalui call center
   - kenaikan maksimal 30%

**Penting: kenaikan limit tidak otomatis, nasabah harus mengajukan.

## Berapa bunga kartu kredit?

<span style="color:red">Bunga 2,00% per bulan</span> untuk saldo yang tidak dibayar penuh.

## Kartu hilang, apa yang harus dilakukan?

Segera hubungi call center untuk pemblokiran kartu.
"""

# Near duplicate: a colleague copied the page and made a few small edits.
FAQ_KARTU_KREDIT_COPY = (
    FAQ_KARTU_KREDIT.replace(
        "_Terakhir diperbarui: Maret 2023_", "_Terakhir diperbarui: April 2023_"
    )
    .replace(
        "Segera hubungi call center untuk pemblokiran kartu.",
        "Segera hubungi call center 24 jam untuk pemblokiran kartu.",
    )
    .replace("Ajukan melalui call center", "Ajukan melalui call center atau cabang")
)

CHAT_OWNER = "Supervisor Layanan Nasabah"
CHAT_OLD_LIMIT_MESSAGE_ID = "msg-0002"
CHAT_ALIASES = ["KK", "CC", "kartu kredit", "KTA", "plafon"]


def _msg(message_id: str, author: str, ts: str, text: str) -> dict[str, str]:
    return {"message_id": message_id, "author": author, "timestamp": ts, "text": text}


def cs_channel() -> dict[str, Any]:
    """Internal CS chat export. Authors are role handles, never real names."""
    return {
        "channel": "cs-internal",
        "exported_at": "2026-11-28T17:00:00+07:00",
        "threads": [
            {
                "thread_id": "thread-001",
                "messages": [
                    _msg("msg-0001", "cs_agent_01", "2026-10-02T09:15:00+07:00",
                         "Ada nasabah tanya limit KK Gold sekarang berapa ya?"),
                    _msg(CHAT_OLD_LIMIT_MESSAGE_ID, "cs_agent_02", "2026-10-02T09:17:00+07:00",
                         f"Setahu saya plafon KK Gold {OLD_GOLD_LIMIT}, ada di FAQ wiki."),
                    _msg("msg-0003", "cs_supervisor_01", "2026-10-02T09:30:00+07:00",
                         "Tolong cek dokumen kebijakan kartu kredit yang berlaku, jangan "
                         "pakai wiki lama."),
                ],
            },
            {
                "thread_id": "thread-002",
                "messages": [
                    _msg("msg-0004", "cs_agent_03", "2026-10-10T13:02:00+07:00",
                         "Iuran tahunan CC Gold berapa? Nasabah komplain ditagih."),
                    _msg("msg-0005", "cs_agent_01", "2026-10-10T13:05:00+07:00",
                         "Iuran CC Gold ditagih di bulan ulang tahun kartu."),
                ],
            },
            {
                "thread_id": "thread-003",
                "messages": [
                    _msg("msg-0006", "cs_agent_02", "2026-10-15T10:20:00+07:00",
                         "Nasabah mau ajukan KTA tenor 24 bulan, bunganya berapa?"),
                    _msg("msg-0007", "cs_agent_04", "2026-10-15T10:24:00+07:00",
                         "Cek tabel suku bunga produk, KTA 24 bulan ada di situ."),
                ],
            },
            {
                "thread_id": "thread-004",
                "messages": [
                    _msg("msg-0008", "cs_agent_04", "2026-11-03T08:45:00+07:00",
                         "Pengaduan kartu kredit hilang, SLA penyelesaiannya berapa hari?"),
                    _msg("msg-0009", "cs_supervisor_01", "2026-11-03T08:50:00+07:00",
                         "Blokir dulu kartunya, lalu ikuti SOP pengaduan untuk SLA-nya."),
                ],
            },
            {
                "thread_id": "thread-005",
                "messages": [
                    _msg("msg-0010", "cs_agent_03", "2026-11-20T15:10:00+07:00",
                         "Promo cashback supermarket KK masih jalan nggak?"),
                    _msg("msg-0011", "cs_agent_02", "2026-11-20T15:12:00+07:00",
                         "Yang 10% sudah selesai, sekarang ada yang 5% sampai akhir tahun."),
                ],
            },
        ],
    }  # fmt: skip
