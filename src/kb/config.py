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

# ---------- embeddings ----------

# Local multilingual model (handles Bahasa Indonesia), pinned to an exact Hugging Face commit
# so every eval run embeds with the same weights.
EMBEDDING_MODEL = "intfloat/multilingual-e5-small"
EMBEDDING_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
EMBEDDING_DIM = 384


def embedder_kind() -> str:
    """'e5' (the real model, default) or 'fake' (deterministic, no download) from KB_EMBEDDER."""
    return os.environ.get("KB_EMBEDDER", "e5")


# ---------- search ----------

# Postgres full-text configuration: Indonesian stemming and stop words ("berapa", "yang"...).
TEXT_SEARCH_CONFIG = "indonesian"

TOP_K = 5  # results returned
CANDIDATES = 20  # taken from each of vector and keyword search before combining

# Combined score = (1 - KEYWORD_WEIGHT) * vector + KEYWORD_WEIGHT * keyword, both scaled to
# 0..1 among the candidates. Keyword matters for exact terms (codes, amounts, column names).
KEYWORD_WEIGHT = 0.3

# Re-ranking adds small bonuses so that, between similar candidates, the newer and more
# official source wins (e.g. the 2025 policy over the 2023 wiki page). They are kept small so
# they break near-ties instead of overriding relevance.
RECENCY_WEIGHT = 0.1
TRUST_WEIGHT = 0.2
# Recency bonus halves for every year since `last_updated`.
RECENCY_HALF_LIFE_DAYS = 365


def kb_schema() -> str:
    """Knowledge base schema for the CLI, API, and MCP server ($KB_SCHEMA, default 'kb').
    Tests point every interface at a throwaway schema this way."""
    return os.environ.get("KB_SCHEMA", KB_SCHEMA)


def admin_token() -> str | None:
    """Token for the admin API ($KB_ADMIN_TOKEN). Unset or shorter than 16 characters means
    admin is off, the safe default for any public deployment."""
    return os.environ.get("KB_ADMIN_TOKEN") or None
