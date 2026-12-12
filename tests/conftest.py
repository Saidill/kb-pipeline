"""Shared test fixtures. All values are sample data, not real sources."""

from datetime import date, datetime
from typing import Any

import pytest

SAMPLE_HASH = "a" * 64


@pytest.fixture
def source_fields() -> dict[str, Any]:
    """Valid SourceMetadata fields for a fictional active policy."""
    return {
        "source_id": "sample_policy_2025",
        "file_path": "policies/sample_policy_2025.pdf",
        "owner": "Sample Owner",
        "team": "product",
        "access": "internal",
        "trust": 1,
        "doc_family": "sample_policy",
        "version": "2025.1",
        "status": "active",
        "effective_from": date(2025, 1, 1),
        "effective_to": None,
        "supersedes": "sample_policy_2023",
        "superseded_by": None,
        "last_updated": date(2025, 1, 1),
        "review_by": date(2026, 1, 1),
        "valid_until": None,
    }


@pytest.fixture
def lineage_fields() -> dict[str, Any]:
    """Valid Lineage fields matching `source_fields`."""
    return {
        "chunk_id": "sample_policy_2025:page-1:0",
        "source_id": "sample_policy_2025",
        "file_path": "policies/sample_policy_2025.pdf",
        "location": "page 1",
        "source_hash": SAMPLE_HASH,
        "ingested_at": datetime(2025, 6, 1, 12, 0, 0),
        "ingestion_run_id": "run-test",
        "pipeline_version": "0.1.0",
    }
