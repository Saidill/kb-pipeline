"""Shared test fixtures. All values are sample data, not real sources."""

import os
from collections.abc import Callable, Iterator
from datetime import date, datetime
from typing import Any

import psycopg
import pytest

from kb.config import database_url
from kb.models import SourceMetadata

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


@pytest.fixture
def make_meta(source_fields: dict[str, Any]) -> Callable[..., SourceMetadata]:
    """Build sample SourceMetadata for a given file path (and optional overrides)."""

    def factory(file_path: str, **overrides: Any) -> SourceMetadata:
        fields = {**source_fields, "file_path": file_path, **overrides}
        return SourceMetadata(**fields)

    return factory


@pytest.fixture
def db_conn() -> Iterator[psycopg.Connection]:
    """Connection to the local Postgres container; the test is skipped if it is not running."""
    try:
        conn = psycopg.connect(database_url(), connect_timeout=2)
    except psycopg.OperationalError as error:
        # In CI the database must be there: a skipped security test would hide a failure.
        if os.environ.get("KB_REQUIRE_DB") == "1":
            pytest.fail(f"KB_REQUIRE_DB=1 but Postgres is unreachable: {error}")
        pytest.skip("Postgres is not running (docker compose up -d db)")
    with conn:
        yield conn
