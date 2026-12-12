"""SQL loader: describe database tables and columns as searchable documents.

Steps, kept separate so the document-building logic can be tested without a database:
1. `load_seed`: run seed.sql inside its own schema (`config.SOURCE_DB_SCHEMA`).
2. `read_tables`: read column names, types, row counts, and a few sample rows.
3. `build_sql_documents`: one document per table plus one per column, each column enriched
   with its plain-language definition from `data_dictionary.yaml`.
"""

from dataclasses import dataclass
from pathlib import Path

import psycopg
import yaml
from psycopg import sql

from kb.config import SOURCE_DB_SCHEMA, SQL_SAMPLE_ROWS
from kb.loaders.base import LoaderError, file_sha256, row_text
from kb.models import Document, DocumentPart, SourceMetadata


@dataclass(frozen=True)
class ColumnInfo:
    name: str
    data_type: str


@dataclass(frozen=True)
class TableInfo:
    name: str
    columns: list[ColumnInfo]
    row_count: int
    sample_rows: list[list[str]]


@dataclass(frozen=True)
class DictionaryEntry:
    definition: str
    unit: str | None
    governed_by: str | None


def load_data_dictionary(path: Path) -> dict[str, DictionaryEntry]:
    """Read `data_dictionary.yaml` into entries keyed by 'table.column'."""
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    columns = content.get("columns") if isinstance(content, dict) else None
    if not isinstance(columns, dict):
        raise LoaderError(f"{path}: expected a top-level 'columns' mapping")
    entries = {}
    for key, value in columns.items():
        if not value.get("definition"):
            raise LoaderError(f"{path}: {key} has no definition")
        entries[key] = DictionaryEntry(
            value["definition"], value.get("unit"), value.get("governed_by")
        )
    return entries


def load_seed(conn: psycopg.Connection, seed_path: Path, schema: str = SOURCE_DB_SCHEMA) -> None:
    """Recreate `schema` and run the seed script inside it, in one transaction."""
    script = seed_path.read_text(encoding="utf-8")
    name = sql.Identifier(schema)
    with conn.transaction():
        conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(name))
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(name))
        # SET LOCAL lasts only for this transaction, so the script cannot touch other schemas.
        conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(name))
        conn.execute(script.encode("utf-8"))  # bytes: run as a plain multi-statement script


def read_tables(
    conn: psycopg.Connection, schema: str = SOURCE_DB_SCHEMA, sample_rows: int = SQL_SAMPLE_ROWS
) -> list[TableInfo]:
    """Describe every table in `schema`, sorted by name. Sample rows are ordered by column 1."""
    table_names = [
        row[0]
        for row in conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY table_name",
            (schema,),
        )
    ]
    tables = []
    for table in table_names:
        columns = [
            ColumnInfo(name, data_type)
            for name, data_type in conn.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
                (schema, table),
            )
        ]
        qualified = sql.Identifier(schema, table)
        count_row = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(qualified)).fetchone()
        samples = conn.execute(
            sql.SQL("SELECT * FROM {} ORDER BY 1 LIMIT %s").format(qualified), (sample_rows,)
        ).fetchall()
        tables.append(
            TableInfo(
                name=table,
                columns=columns,
                row_count=count_row[0] if count_row else 0,
                sample_rows=[["" if v is None else str(v) for v in row] for row in samples],
            )
        )
    return tables


def build_sql_documents(
    meta: SourceMetadata,
    source_hash: str,
    tables: list[TableInfo],
    dictionary: dict[str, DictionaryEntry],
) -> list[Document]:
    """One document per table and one per column. Fails if dictionary and schema disagree."""
    columns_in_db = {f"{t.name}.{c.name}" for t in tables for c in t.columns}
    if missing := sorted(columns_in_db - set(dictionary)):
        raise LoaderError(f"columns missing from data_dictionary.yaml: {missing}")
    if unknown := sorted(set(dictionary) - columns_in_db):
        raise LoaderError(f"data_dictionary.yaml has columns not in the database: {unknown}")

    documents = []
    for table in tables:
        documents.append(_document(meta, source_hash, _table_part(table, dictionary)))
        for index, column in enumerate(table.columns):
            entry = dictionary[f"{table.name}.{column.name}"]
            documents.append(_document(meta, source_hash, _column_part(table, index, entry)))
    return documents


def load_sql(
    path: Path,
    meta: SourceMetadata,
    conn: psycopg.Connection,
    dictionary: dict[str, DictionaryEntry],
    schema: str = SOURCE_DB_SCHEMA,
) -> list[Document]:
    """Load seed.sql into Postgres and describe its tables and columns."""
    load_seed(conn, path, schema)
    return build_sql_documents(meta, file_sha256(path), read_tables(conn, schema), dictionary)


def _document(meta: SourceMetadata, source_hash: str, part: DocumentPart) -> Document:
    return Document(source=meta, source_hash=source_hash, parts=[part])


def _table_part(table: TableInfo, dictionary: dict[str, DictionaryEntry]) -> DocumentPart:
    header = [c.name for c in table.columns]
    lines = [f"Tabel database {table.name}, {table.row_count} baris.", "Kolom:"]
    for column in table.columns:
        definition = dictionary[f"{table.name}.{column.name}"].definition
        lines.append(f"- {column.name} ({column.data_type}): {definition}")
    if table.sample_rows:
        lines.append("Contoh baris:")
        lines += [f"- {row_text(header, row)}" for row in table.sample_rows]
    return DocumentPart(
        location=f"table {table.name}",
        text="\n".join(lines),
        fields={"table": table.name, "row_count": str(table.row_count)},
    )


def _column_part(table: TableInfo, index: int, entry: DictionaryEntry) -> DocumentPart:
    column = table.columns[index]
    examples = ", ".join(row[index] for row in table.sample_rows)
    lines = [
        f"Kolom database {table.name}.{column.name} ({column.data_type}) di tabel {table.name}.",
        f"Definisi: {entry.definition}",
    ]
    if entry.unit:
        lines.append(f"Satuan: {entry.unit}")
    if entry.governed_by:
        lines.append(f"Diatur oleh: {entry.governed_by}")
    if examples:
        lines.append(f"Contoh nilai: {examples}")
    return DocumentPart(
        location=f"column {table.name}.{column.name}",
        text="\n".join(lines),
        fields={
            "table": table.name,
            "column": column.name,
            "data_type": column.data_type,
            "governed_by": entry.governed_by or "",
        },
    )
