"""Central configuration. Thresholds, weights, and fixed dates live here, not in code."""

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
