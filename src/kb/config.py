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
