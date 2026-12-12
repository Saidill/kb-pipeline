"""Central configuration. Thresholds, weights, and fixed dates live here, not in code."""

import os
from datetime import UTC, date, datetime

# "Today" for the whole project: expiry, "in force", and stale checks use this date instead of
# the system clock, so data, tests, and evals give the same result next year as they do now.
REFERENCE_DATE = date(2026, 12, 1)

# Seed for every random choice in the synthetic data generator.
SYNTHETIC_SEED = 42

# Timestamp written into generated files (PDF creation date, Office document properties).
# A fixed value instead of "now" keeps generated files byte-identical across runs. It is in
# UTC because a naive time would be written with the machine's local timezone.
SYNTHETIC_FILE_TIMESTAMP = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)

# ---------- database ----------

# Read from the environment (see .env.example). The default matches docker-compose.yml so a
# fresh checkout works without extra setup; it is a local dev credential, not a secret.
DEFAULT_DATABASE_URL = "postgresql://kb:kb@localhost:5433/kb"

# Schema that holds the synthetic company tables from seed.sql, kept apart from the
# knowledge base tables so loading the source data can never touch the index.
SOURCE_DB_SCHEMA = "source_db"

# Example rows shown in each SQL table document. Small, because they illustrate the
# table's shape; they are not meant to make every row searchable.
SQL_SAMPLE_ROWS = 3


def database_url() -> str:
    """Postgres connection string from `DATABASE_URL`, or the local docker default."""
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


# Schema for the knowledge base tables (chunks, ingestion runs, ingestion log).
KB_SCHEMA = "kb"

# ---------- cleaning ----------

# A line is treated as boilerplate (repeated header/footer) only if it appears on every page
# of a document with at least this many pages. Digits are ignored when comparing lines, so
# "Halaman 1" and "Halaman 2" count as the same footer.
BOILERPLATE_MIN_PAGES = 2

# PDF text arrives as wrapped lines. A line no longer than this that does not end a sentence
# is treated as a heading; a longer one is a wrapped line and is joined with the next line.
HEADING_MAX_CHARS = 80

# ---------- dedup ----------

# Two documents from different doc families are near duplicates when the Jaccard similarity
# of their word shingles is at least this value. Measured on the synthetic corpus: the planted
# wiki copy scores 0.84, the most similar unrelated pair only 0.04. 0.6 leaves a wide margin
# on both sides. Re-measure when the corpus changes.
NEAR_DUP_THRESHOLD = 0.6
# Shingle size in words. 3 words keeps word order without being too sensitive to small edits.
NEAR_DUP_SHINGLE_WORDS = 3

# ---------- chunking ----------

# Prose sections shorter than this are merged into the next section (e.g. a document title).
MIN_CHUNK_CHARS = 60
# Sections longer than this are split at line boundaries. Well below the ~512-token input
# limit of the embedding model, so no text is silently truncated.
MAX_CHUNK_CHARS = 1500

# ---------- access ----------

# Which access labels each role may see (docs/MVP_PLAN.md, "Roles and access").
ROLE_ACCESS: dict[str, frozenset[str]] = {
    "staff": frozenset({"internal"}),
    "cs": frozenset({"internal", "cs"}),
    "risk": frozenset({"internal", "risk"}),
    "hr": frozenset({"internal", "hr"}),
    "audit": frozenset({"internal", "cs", "risk", "hr", "confidential"}),
}
