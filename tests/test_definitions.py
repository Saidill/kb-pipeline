"""get_definition: glossary for everyone, columns only for roles that may see the data."""

import pytest

from kb.definitions import dictionary_access, get_definition
from kb.loaders.sql import DictionaryEntry

GLOSSARY = {"Kartu Kredit": ["KK", "CC"], "Limit Kredit": ["plafon", "lmt"]}
DICTIONARY = {
    "cust.lmt_amt": DictionaryEntry("Batas kredit nasabah.", "Rupiah", "kebijakan_kartu_kredit"),
    "cust.cust_id": DictionaryEntry("Nomor nasabah.", None, None),
    "txn.cust_id": DictionaryEntry("Pemilik transaksi.", None, None),
}


def define(term: str, role: str) -> list[dict]:
    result = get_definition(
        term, role, glossary=GLOSSARY, dictionary=DICTIONARY, dictionary_labels={"risk"}
    )
    return result["matches"]


@pytest.mark.parametrize("term", ["KK", "kk", "Kartu Kredit", " cc "])
def test_glossary_term_or_alias(term: str) -> None:
    assert define(term, "staff") == [
        {"type": "glossary", "term": "Kartu Kredit", "aliases": ["KK", "CC"]}
    ]


def test_column_by_full_or_short_name_for_allowed_role() -> None:
    assert [m["column"] for m in define("cust_id", "risk")] == ["cust.cust_id", "txn.cust_id"]
    [lmt] = [m for m in define("cust.lmt_amt", "risk") if m["type"] == "column"]
    assert lmt["unit"] == "Rupiah" and lmt["governed_by"] == "kebijakan_kartu_kredit"


def test_column_hidden_from_roles_without_access_like_an_unknown_term() -> None:
    assert define("cust.lmt_amt", "cs") == define("no_such_column", "cs") == []
    assert define("cust.lmt_amt", "audit")  # audit may see everything


def test_unknown_role_rejected() -> None:
    with pytest.raises(ValueError):
        define("KK", "admin")


def test_dictionary_access_comes_from_sql_sources(make_meta) -> None:  # noqa: ANN001
    catalog = {
        "db": make_meta("db/seed.sql", source_id="db", access="risk"),
        "doc": make_meta("doc.pdf", source_id="doc", access="internal"),
    }
    assert dictionary_access(catalog) == {"risk"}
