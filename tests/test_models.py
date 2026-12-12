from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from kb.models import (
    Chunk,
    Document,
    DocumentPart,
    Lineage,
    Role,
    ScoreBreakdown,
    SearchResult,
    SourceMetadata,
    Status,
)
from tests.conftest import SAMPLE_HASH


def test_valid_source_metadata_parses(source_fields: dict[str, Any]) -> None:
    meta = SourceMetadata(**source_fields)
    assert meta.status is Status.ACTIVE


@pytest.mark.parametrize("missing", ["access", "status", "effective_to", "valid_until", "owner"])
def test_missing_metadata_field_fails_loudly(source_fields: dict[str, Any], missing: str) -> None:
    # Nullable fields must still be written explicitly, so a forgotten key is caught.
    del source_fields[missing]
    with pytest.raises(ValidationError):
        SourceMetadata(**source_fields)


def test_unknown_metadata_field_rejected(source_fields: dict[str, Any]) -> None:
    source_fields["acess"] = "internal"  # typo
    with pytest.raises(ValidationError):
        SourceMetadata(**source_fields)


@pytest.mark.parametrize("field,value", [("access", "public"), ("status", "live"), ("trust", 5)])
def test_invalid_enum_values_rejected(
    source_fields: dict[str, Any], field: str, value: Any
) -> None:
    source_fields[field] = value
    with pytest.raises(ValidationError):
        SourceMetadata(**source_fields)


def test_unknown_role_rejected() -> None:
    with pytest.raises(ValueError):
        Role("admin")


def test_effective_to_before_from_rejected(source_fields: dict[str, Any]) -> None:
    source_fields["effective_to"] = date(2024, 12, 31)
    with pytest.raises(ValidationError):
        SourceMetadata(**source_fields)


@pytest.mark.parametrize(
    "status,effective_from,effective_to,on,expected",
    [
        ("active", date(2025, 1, 1), None, date(2025, 6, 1), True),
        ("active", date(2025, 1, 1), None, date(2024, 12, 31), False),  # not yet in force
        ("active", date(2023, 1, 1), date(2024, 12, 31), date(2025, 1, 1), False),  # ended
        ("active", date(2023, 1, 1), date(2024, 12, 31), date(2024, 12, 31), True),  # last day
        ("draft", date(2025, 1, 1), None, date(2025, 6, 1), False),  # newest but a draft
        ("superseded", date(2023, 1, 1), date(2024, 12, 31), date(2025, 6, 1), False),  # today
        ("superseded", date(2023, 1, 1), date(2024, 12, 31), date(2024, 6, 1), True),  # as-of
        ("archived", date(2020, 1, 1), date(2021, 12, 31), date(2021, 6, 1), True),
    ],
)
def test_is_in_force(
    source_fields: dict[str, Any],
    status: str,
    effective_from: date,
    effective_to: date | None,
    on: date,
    expected: bool,
) -> None:
    source_fields.update(status=status, effective_from=effective_from, effective_to=effective_to)
    assert SourceMetadata(**source_fields).is_in_force(on) is expected


@pytest.mark.parametrize("status", ["superseded", "archived"])
def test_retired_version_requires_end_date(source_fields: dict[str, Any], status: str) -> None:
    source_fields.update(status=status, effective_to=None)
    with pytest.raises(ValidationError):
        SourceMetadata(**source_fields)


def test_document_text_joins_parts(source_fields: dict[str, Any]) -> None:
    doc = Document(
        source=SourceMetadata(**source_fields),
        source_hash=SAMPLE_HASH,
        parts=[
            DocumentPart(location="page 1", text="Bagian satu."),
            DocumentPart(location="page 2", text="Bagian dua."),
        ],
    )
    assert doc.text == "Bagian satu.\n\nBagian dua."


def test_document_requires_valid_hash_and_parts(source_fields: dict[str, Any]) -> None:
    meta = SourceMetadata(**source_fields)
    with pytest.raises(ValidationError):
        Document(
            source=meta, source_hash="not-a-hash", parts=[DocumentPart(location="p1", text="x")]
        )
    with pytest.raises(ValidationError):
        Document(source=meta, source_hash=SAMPLE_HASH, parts=[])


def test_chunk_lineage_must_match_source(
    source_fields: dict[str, Any], lineage_fields: dict[str, Any]
) -> None:
    meta = SourceMetadata(**source_fields)
    chunk = Chunk(text="t", normalized_text="t", source=meta, lineage=Lineage(**lineage_fields))
    assert chunk.chunk_id == lineage_fields["chunk_id"]

    lineage_fields["source_id"] = "other_source"
    with pytest.raises(ValidationError):
        Chunk(text="t", normalized_text="t", source=meta, lineage=Lineage(**lineage_fields))


def test_models_are_immutable(source_fields: dict[str, Any]) -> None:
    meta = SourceMetadata(**source_fields)
    with pytest.raises(ValidationError):
        meta.access = "confidential"  # type: ignore[misc]


def test_search_result_rank_starts_at_one(
    source_fields: dict[str, Any], lineage_fields: dict[str, Any]
) -> None:
    chunk = Chunk(
        text="t",
        normalized_text="t",
        source=SourceMetadata(**source_fields),
        lineage=Lineage(**lineage_fields),
    )
    scores = ScoreBreakdown(vector=0.8, keyword=None, recency=None, trust=None, final=0.8)
    assert SearchResult(rank=1, chunk=chunk, scores=scores).rank == 1
    with pytest.raises(ValidationError):
        SearchResult(rank=0, chunk=chunk, scores=scores)
