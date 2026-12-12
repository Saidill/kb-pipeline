"""Helpers shared by all loaders."""

import hashlib
from pathlib import Path

from kb.models import Document, DocumentPart, SourceMetadata


class LoaderError(ValueError):
    """A source file could not be turned into a Document."""


def file_sha256(path: Path) -> str:
    """SHA-256 of the raw file bytes, used for lineage, exact dedup, and change detection."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_document(meta: SourceMetadata, path: Path, parts: list[DocumentPart]) -> Document:
    """Build a Document, failing loudly if the loader found no content."""
    parts = [part for part in parts if part.text.strip()]
    if not parts:
        raise LoaderError(f"{meta.file_path}: no text found")
    return Document(source=meta, source_hash=file_sha256(path), parts=parts)


def row_text(header: list[str], values: list[str]) -> str:
    """Render one table row as 'Header: value' pairs so each value keeps its meaning."""
    return "; ".join(f"{name}: {value}" for name, value in zip(header, values, strict=True))


def cell_to_str(value: object) -> str:
    """Spreadsheet cell as text. Empty cells become ''."""
    return "" if value is None else str(value)
