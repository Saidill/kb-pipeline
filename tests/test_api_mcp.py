"""API and MCP behaviour beyond parity: health, as_of, configs, tool listing, errors."""

import asyncio
import json
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError

from kb.api import create_app
from kb.config import database_url
from kb.embed import FakeEmbedder
from kb.loaders.sql import DictionaryEntry
from kb.mcp_server import build_server
from tests.db_helpers import index_chunks, make_chunk, temp_schema

SCHEMA = "kb_test_api"


def connect() -> psycopg.Connection:
    return psycopg.connect(database_url())


@pytest.fixture
def client(db_conn: psycopg.Connection, make_meta) -> Iterator[TestClient]:  # noqa: ANN001
    chunk = make_chunk(make_meta("p.pdf", source_id="p"), 1, "Limit kartu gold sepuluh juta.")
    with temp_schema(db_conn, SCHEMA) as schema:
        index_chunks(db_conn, schema, [chunk])
        yield TestClient(
            create_app(embedder=FakeEmbedder(), glossary={}, connect=connect, schema=schema)
        )


@pytest.mark.db
def test_health_reports_index(client: TestClient) -> None:
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["index_run"] == "run-test"


@pytest.mark.db
def test_search_response_shape(client: TestClient) -> None:
    body = client.get("/search", params={"q": "limit kartu gold", "role": "staff"}).json()
    assert body["count"] == 1 and body["role"] == "staff" and body["as_of"] is None
    result = body["results"][0]
    assert result["chunk_id"] == "p#001" and result["status"] == "active"
    assert set(result["scores"]) == {"final", "vector", "keyword", "recency", "trust"}


@pytest.mark.db
def test_search_as_of_and_bad_config(client: TestClient) -> None:
    params = {"q": "limit", "role": "staff", "as_of": "2020-01-01"}
    assert client.get("/search", params=params).json()["count"] == 0  # nothing in force then
    bad = client.get("/search", params={"q": "limit", "role": "staff", "config": "nope"})
    assert bad.status_code == 400


def test_health_when_database_is_down() -> None:
    def broken() -> psycopg.Connection:
        raise psycopg.OperationalError("down")

    api = TestClient(create_app(embedder=FakeEmbedder(), glossary={}, connect=broken, schema="x"))
    response = api.get("/health")
    assert response.status_code == 503 and response.json() == {"detail": "database unavailable"}


def server(**overrides):  # noqa: ANN003, ANN201
    options = {
        "embedder_factory": FakeEmbedder,
        "glossary": {"Kartu Kredit": ["KK"]},
        "dictionary": {"cust.lmt_amt": DictionaryEntry("Batas kredit.", "Rupiah", None)},
        "dictionary_labels": {"risk"},
        "connect": connect,
        "schema": SCHEMA,
        **overrides,
    }
    return build_server(**options)


def test_mcp_lists_both_tools_with_role_required() -> None:
    tools = {t.name: t for t in asyncio.run(server().list_tools())}
    assert set(tools) == {"search_knowledge", "get_definition"}
    for tool in tools.values():
        assert "role" in tool.input_schema["required"]


def test_mcp_get_definition() -> None:
    result = asyncio.run(server().call_tool("get_definition", {"term": "lmt_amt", "role": "risk"}))
    assert json.loads(result.content[0].text)["matches"][0]["column"] == "cust.lmt_amt"


def test_mcp_rejects_bad_as_of() -> None:
    args = {"query": "x", "role": "staff", "as_of": "31-12-2024"}
    with pytest.raises(ToolError, match="YYYY-MM-DD"):
        asyncio.run(server().call_tool("search_knowledge", args))


def test_mcp_starts_without_loading_the_embedder() -> None:
    def explode() -> FakeEmbedder:
        raise AssertionError("embedder loaded at startup")

    asyncio.run(server(embedder_factory=explode).list_tools())
