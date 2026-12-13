"""MCP server with two tools, for use from Claude Desktop or any MCP client.

- search_knowledge(query, role, as_of?): the same `search()` as the CLI and API
- get_definition(term, role): glossary term or database column

Both take a required role: there is no role-less access through any interface.
"""

from collections.abc import Callable
from datetime import date
from functools import cache
from typing import Any

import psycopg
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from kb.definitions import get_definition
from kb.embed import Embedder
from kb.loaders.sql import DictionaryEntry
from kb.models import Role
from kb.search import SearchError, result_to_dict, search
from kb.tagging import Glossary

INSTRUCTIONS = (
    "Search an internal knowledge base. Always pass the user's role (staff, cs, risk, hr, "
    "audit); results are limited to what that role may see. Every result carries its source, "
    "version, status, and location so answers can be cited."
)


def _role(value: str) -> Role:
    try:
        return Role(value)
    except ValueError as error:
        raise ToolError("unknown role; use one of: staff, cs, risk, hr, audit") from error


def build_server(
    *,
    embedder_factory: Callable[[], Embedder],
    glossary: Glossary,
    dictionary: dict[str, DictionaryEntry],
    dictionary_labels: set[str],
    connect: Callable[[], psycopg.Connection],
    schema: str,
) -> MCPServer:
    """Build the server. The embedder is created on first use, so the server starts fast
    (MCP clients often time out a slow start)."""
    server = MCPServer("kb-pipeline", instructions=INSTRUCTIONS)
    embedder = cache(embedder_factory)

    @server.tool()
    def search_knowledge(query: str, role: str, as_of: str | None = None) -> dict[str, Any]:
        """Search the knowledge base as `role`. Optional `as_of` (YYYY-MM-DD) returns the
        versions in force on that date instead of today."""
        checked_role = _role(role)
        try:
            day = date.fromisoformat(as_of) if as_of else None
        except ValueError as error:
            raise ToolError("as_of must be a date in YYYY-MM-DD format") from error
        try:
            with connect() as conn:
                results = search(
                    conn,
                    query,
                    checked_role,
                    embedder=embedder(),
                    glossary=glossary,
                    as_of=day,
                    schema=schema,
                )
        except SearchError as error:
            raise ToolError(str(error)) from error
        return {"count": len(results), "results": [result_to_dict(r) for r in results]}

    # Registered as "get_definition" (the name in the spec); the Python name differs only so
    # it does not shadow the imported function.
    @server.tool(name="get_definition")
    def get_definition_tool(term: str, role: str) -> dict[str, Any]:
        """Official glossary term and aliases for `term`, or the meaning of a database column
        (e.g. 'lmt_amt'). Column definitions are shown only to roles that may see the data."""
        return get_definition(
            term,
            _role(role),
            glossary=glossary,
            dictionary=dictionary,
            dictionary_labels=dictionary_labels,
        )

    return server
