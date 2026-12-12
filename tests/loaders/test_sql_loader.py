"""SQL loader tests. Document building is tested without a database; loading needs Postgres."""

from collections.abc import Callable
from pathlib import Path

import psycopg
import pytest
import yaml

from kb.loaders.base import LoaderError
from kb.loaders.sql import (
    ColumnInfo,
    DictionaryEntry,
    TableInfo,
    build_sql_documents,
    load_data_dictionary,
    load_seed,
    read_tables,
)
from kb.models import SourceMetadata
from tests.conftest import SAMPLE_HASH

MakeMeta = Callable[..., SourceMetadata]
TEST_SCHEMA = "kb_test_source"

TABLE = TableInfo(
    name="acct",
    columns=[ColumnInfo("acct_id", "character varying"), ColumnInfo("bal_amt", "numeric")],
    row_count=2,
    sample_rows=[["A1", "100"], ["A2", "250"]],
)
DICTIONARY = {
    "acct.acct_id": DictionaryEntry("Nomor akun contoh.", None, None),
    "acct.bal_amt": DictionaryEntry("Saldo akun contoh.", "Rupiah", "kebijakan_contoh"),
}


def test_one_document_per_table_and_per_column(make_meta: MakeMeta) -> None:
    docs = build_sql_documents(make_meta("db/seed.sql"), SAMPLE_HASH, [TABLE], DICTIONARY)

    assert [d.parts[0].location for d in docs] == [
        "table acct",
        "column acct.acct_id",
        "column acct.bal_amt",
    ]
    table_text = docs[0].parts[0].text
    assert "Tabel database acct, 2 baris." in table_text
    assert "- bal_amt (numeric): Saldo akun contoh." in table_text
    assert "- acct_id: A1; bal_amt: 100" in table_text

    column = docs[2].parts[0]
    assert "Definisi: Saldo akun contoh." in column.text
    assert "Satuan: Rupiah" in column.text
    assert "Contoh nilai: 100, 250" in column.text
    assert column.fields["governed_by"] == "kebijakan_contoh"
    assert all(d.source_hash == SAMPLE_HASH for d in docs)


def test_column_missing_from_dictionary_fails(make_meta: MakeMeta) -> None:
    partial = {"acct.acct_id": DICTIONARY["acct.acct_id"]}
    with pytest.raises(LoaderError, match="missing from data_dictionary"):
        build_sql_documents(make_meta("db/seed.sql"), SAMPLE_HASH, [TABLE], partial)


def test_dictionary_column_not_in_database_fails(make_meta: MakeMeta) -> None:
    extra = {**DICTIONARY, "acct.ghost": DictionaryEntry("Tidak ada.", None, None)}
    with pytest.raises(LoaderError, match="not in the database"):
        build_sql_documents(make_meta("db/seed.sql"), SAMPLE_HASH, [TABLE], extra)


def test_data_dictionary_requires_definitions(tmp_path: Path) -> None:
    path = tmp_path / "data_dictionary.yaml"
    path.write_text(yaml.safe_dump({"columns": {"t.c": {"definition": "", "unit": None}}}))
    with pytest.raises(LoaderError, match="no definition"):
        load_data_dictionary(path)


@pytest.mark.db
def test_load_seed_into_its_own_schema(tmp_path: Path, db_conn: psycopg.Connection) -> None:
    seed = tmp_path / "seed.sql"
    seed.write_text(
        "DROP TABLE IF EXISTS acct;\n"
        "CREATE TABLE acct (acct_id VARCHAR(5) PRIMARY KEY, bal_amt NUMERIC(10, 0));\n"
        "INSERT INTO acct VALUES ('A2', 250);\n"
        "INSERT INTO acct VALUES ('A1', 100);\n"
        "INSERT INTO acct VALUES ('A3', 75);\n"
    )
    try:
        load_seed(db_conn, seed, TEST_SCHEMA)
        load_seed(db_conn, seed, TEST_SCHEMA)  # re-running replaces the schema cleanly
        tables = read_tables(db_conn, TEST_SCHEMA, sample_rows=2)

        assert tables == [
            TableInfo(
                name="acct",
                columns=[
                    ColumnInfo("acct_id", "character varying"),
                    ColumnInfo("bal_amt", "numeric"),
                ],
                row_count=3,
                sample_rows=[["A1", "100"], ["A2", "250"]],  # ordered by first column
            )
        ]
        public = db_conn.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = 'acct'"
        ).fetchone()
        assert public == (0,), "seed must not create tables outside its schema"
    finally:
        db_conn.execute(f"DROP SCHEMA IF EXISTS {TEST_SCHEMA} CASCADE")
        db_conn.commit()
