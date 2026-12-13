"""Loaders: turn each source file into `Document`s with metadata from `sources.yaml`."""

from collections.abc import Callable
from pathlib import Path

import psycopg

from kb.config import SOURCE_DB_SCHEMA
from kb.loaders.base import LoaderError
from kb.loaders.chat_json import load_chat_json
from kb.loaders.docx import load_docx
from kb.loaders.excel_csv import load_csv, load_xlsx
from kb.loaders.markdown import load_markdown
from kb.loaders.pdf import load_pdf
from kb.loaders.sql import load_data_dictionary, load_sql
from kb.models import Document, SourceMetadata
from kb.sources import check_catalog_matches_files, load_sources

FILE_LOADERS: dict[str, Callable[[Path, SourceMetadata], Document]] = {
    ".pdf": load_pdf,
    ".docx": load_docx,
    ".xlsx": load_xlsx,
    ".csv": load_csv,
    ".md": load_markdown,
    ".json": load_chat_json,
}

__all__ = ["FILE_LOADERS", "LoaderError", "load_all", "load_file_source"]


def load_file_source(raw_dir: Path, meta: SourceMetadata) -> Document:
    """Load one non-database source."""
    path = raw_dir / meta.file_path
    loader = FILE_LOADERS.get(path.suffix.lower())
    if loader is None:
        raise LoaderError(f"{meta.file_path}: no loader for {path.suffix!r} files")
    return loader(path, meta)


def load_all(
    data_dir: Path, conn: psycopg.Connection | None, source_schema: str = SOURCE_DB_SCHEMA
) -> list[Document]:
    """Load every source listed in `data_dir/sources.yaml`, in catalog order.

    Fails loudly if the catalog and `data_dir/raw/` disagree, or if a SQL source exists but
    no database connection was given.
    """
    raw_dir = data_dir / "raw"
    catalog = load_sources(data_dir / "sources.yaml")
    check_catalog_matches_files(catalog, raw_dir)

    documents: list[Document] = []
    for meta in catalog.values():
        if meta.file_path.endswith(".sql"):
            if conn is None:
                raise LoaderError(f"{meta.file_path}: SQL sources need a database connection")
            dictionary = load_data_dictionary(data_dir / "data_dictionary.yaml")
            documents += load_sql(raw_dir / meta.file_path, meta, conn, dictionary, source_schema)
        else:
            documents.append(load_file_source(raw_dir, meta))
    return documents
