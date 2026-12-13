"""Interface parity: CLI, API, and MCP return identical results for the same query and role,
across the whole role x access matrix and the adversarial queries. All three must also
reject unknown and missing roles."""

import asyncio
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError
from typer.testing import CliRunner

from kb.api import create_app
from kb.cli import app as cli_app
from kb.config import database_url
from kb.embed import FakeEmbedder
from kb.mcp_server import build_server
from kb.models import Access, SourceMetadata
from tests.db_helpers import index_chunks, temp_schema
from tests.security.test_search_access import ADVERSARIAL, EXPECTED, corpus

SCHEMA = "kb_test_parity"
MakeMeta = Callable[..., SourceMetadata]
QUERIES = [f"zeta{a.value}" for a in Access] + ADVERSARIAL


def connect() -> psycopg.Connection:
    return psycopg.connect(database_url())


class Interfaces:
    """The three interfaces, all pointed at the same throwaway schema and fake embedder."""

    def __init__(self, data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.data = data
        self.api = TestClient(
            create_app(embedder=FakeEmbedder(), glossary={}, connect=connect, schema=SCHEMA)
        )
        self.mcp = build_server(
            embedder_factory=FakeEmbedder,
            glossary={},
            dictionary={},
            dictionary_labels=set(),
            connect=connect,
            schema=SCHEMA,
        )
        monkeypatch.setenv("KB_SCHEMA", SCHEMA)
        monkeypatch.setenv("KB_EMBEDDER", "fake")

    def cli(self, query: str, role: str) -> list[dict[str, Any]]:
        args = ["search", query, "--role", role, "--json", "--data", str(self.data)]
        result = CliRunner().invoke(cli_app, args)
        assert result.exit_code == 0, result.output
        return [] if result.output.strip() == "No results." else json.loads(result.output)

    def http(self, query: str, role: str) -> list[dict[str, Any]]:
        response = self.api.get("/search", params={"q": query, "role": role})
        assert response.status_code == 200, response.text
        return response.json()["results"]

    def tool(self, query: str, role: str) -> list[dict[str, Any]]:
        result = asyncio.run(self.mcp.call_tool("search_knowledge", {"query": query, "role": role}))
        return json.loads(result.content[0].text)["results"]


@pytest.fixture
def interfaces(
    db_conn: psycopg.Connection,
    make_meta: MakeMeta,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Interfaces]:
    (tmp_path / "glossary.yaml").write_text("terms: {}\n")
    with temp_schema(db_conn, SCHEMA) as schema:
        index_chunks(db_conn, schema, corpus(make_meta))
        yield Interfaces(tmp_path, monkeypatch)


@pytest.mark.db
@pytest.mark.parametrize("role", list(EXPECTED))
def test_cli_api_and_mcp_return_identical_results(interfaces: Interfaces, role: str) -> None:
    for query in QUERIES:
        via_cli = interfaces.cli(query, role)
        via_api = interfaces.http(query, role)
        via_mcp = interfaces.tool(query, role)
        assert via_cli == via_api == via_mcp, query
        assert {r["access"] for r in via_api} <= EXPECTED[role], (role, query)


@pytest.mark.db
@pytest.mark.parametrize("role", list(EXPECTED))
@pytest.mark.parametrize("label", [a.value for a in Access])
def test_matrix_through_every_interface(interfaces: Interfaces, role: str, label: str) -> None:
    allowed = label in EXPECTED[role]
    for search in (interfaces.cli, interfaces.http, interfaces.tool):
        found = {r["access"] for r in search(f"zeta{label}", role)}
        assert (label in found) is allowed, (search.__name__, role, label)


def test_api_rejects_unknown_and_missing_roles() -> None:
    client = TestClient(
        create_app(
            embedder=FakeEmbedder(),
            glossary={},
            connect=lambda: pytest.fail("database used before role validation"),
            schema=SCHEMA,
        )
    )
    for params in ({"q": "x", "role": "admin"}, {"q": "x"}, {"q": "x", "role": ""}):
        response = client.get("/search", params=params)
        assert response.status_code == 422, params
        assert "temuan" not in response.text.lower()


@pytest.mark.parametrize("role", ["admin", "", "AUDIT"])
def test_mcp_rejects_unknown_roles_before_any_query(role: str) -> None:
    server = build_server(
        embedder_factory=FakeEmbedder,
        glossary={},
        dictionary={},
        dictionary_labels=set(),
        connect=lambda: pytest.fail("database used before role validation"),
        schema=SCHEMA,
    )
    with pytest.raises(ToolError, match="unknown role"):
        asyncio.run(server.call_tool("search_knowledge", {"query": "x", "role": role}))
    with pytest.raises(ToolError, match="unknown role"):
        asyncio.run(server.call_tool("get_definition", {"term": "x", "role": role}))


def test_mcp_requires_a_role_argument() -> None:
    server = build_server(
        embedder_factory=FakeEmbedder,
        glossary={},
        dictionary={},
        dictionary_labels=set(),
        connect=lambda: pytest.fail("database used"),
        schema=SCHEMA,
    )
    with pytest.raises(ToolError):
        asyncio.run(server.call_tool("search_knowledge", {"query": "x"}))
