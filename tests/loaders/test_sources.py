"""Tests for reading sources.yaml and checking it against the files on disk."""

from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

from kb.sources import SourceCatalogError, check_catalog_matches_files, load_sources


def entry(source_id: str, path: str, **overrides: Any) -> dict[str, Any]:
    base = {
        "id": source_id,
        "path": path,
        "owner": "Tim Contoh",
        "team": "product",
        "access": "internal",
        "trust": 1,
        "doc_family": source_id,
        "version": "1",
        "status": "active",
        "effective_from": date(2025, 1, 1),
        "effective_to": None,
        "supersedes": None,
        "superseded_by": None,
        "last_updated": date(2025, 1, 1),
        "review_by": date(2027, 1, 1),
        "valid_until": None,
    }
    return {**base, **overrides}


def write_catalog(tmp_path: Path, entries: list[dict[str, Any]]) -> Path:
    path = tmp_path / "sources.yaml"
    path.write_text(yaml.safe_dump({"sources": entries}), encoding="utf-8")
    return path


def test_loads_entries_keyed_by_id(tmp_path: Path) -> None:
    catalog = load_sources(write_catalog(tmp_path, [entry("a", "a.md"), entry("b", "b.md")]))
    assert list(catalog) == ["a", "b"]
    assert catalog["a"].file_path == "a.md"


def test_missing_field_names_the_entry(tmp_path: Path) -> None:
    bad = entry("a", "a.md")
    del bad["access"]
    with pytest.raises(SourceCatalogError, match="entry #0"):
        load_sources(write_catalog(tmp_path, [bad]))


@pytest.mark.parametrize(
    "entries,error",
    [
        ([entry("a", "a.md"), entry("a", "b.md")], "duplicate source id"),
        ([entry("a", "a.md"), entry("b", "a.md")], "duplicate source path"),
        ([entry("a", "a.md", supersedes="ghost")], "unknown source"),
    ],
)
def test_catalog_errors(tmp_path: Path, entries: list[dict[str, Any]], error: str) -> None:
    with pytest.raises(SourceCatalogError, match=error):
        load_sources(write_catalog(tmp_path, entries))


def test_unregistered_and_missing_files_fail_loudly(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "a.md").write_text("a")
    (raw / "extra.md").write_text("not in catalog")
    catalog = load_sources(write_catalog(tmp_path, [entry("a", "a.md"), entry("b", "b.md")]))

    with pytest.raises(SourceCatalogError) as info:
        check_catalog_matches_files(catalog, raw)
    assert "extra.md" in str(info.value) and "b.md" in str(info.value)


def test_hidden_files_are_ignored(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "a.md").write_text("a")
    (raw / ".DS_Store").write_bytes(b"\x00")  # created by macOS Finder
    catalog = load_sources(write_catalog(tmp_path, [entry("a", "a.md")]))
    check_catalog_matches_files(catalog, raw)
