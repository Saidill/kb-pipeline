"""`get_definition`: look up a term in the glossary and a column in the data dictionary.

Glossary terms are company-wide vocabulary and visible to every role. Data dictionary
entries describe tables of the SQL source, so they are shown only to roles that may see that
source; for other roles a column name behaves exactly like an unknown term.
"""

from typing import Any

from kb.access import allowed_access
from kb.loaders.sql import DictionaryEntry
from kb.models import Role, SourceMetadata
from kb.tagging import Glossary


def dictionary_access(catalog: dict[str, SourceMetadata]) -> set[str]:
    """Access labels of the SQL sources the data dictionary describes."""
    return {m.access.value for m in catalog.values() if m.file_path.endswith(".sql")}


def get_definition(
    term: str,
    role: Role | str,
    *,
    glossary: Glossary,
    dictionary: dict[str, DictionaryEntry],
    dictionary_labels: set[str],
) -> dict[str, Any]:
    """Matches for `term`: glossary entries (term or alias) and, if allowed, columns
    ('cust.lmt_amt' or just 'lmt_amt'). Unknown roles raise ValueError first."""
    allowed = set(allowed_access(role))
    wanted = term.strip().casefold()
    matches: list[dict[str, Any]] = []
    for official, aliases in glossary.items():
        if wanted == official.casefold() or wanted in {a.casefold() for a in aliases}:
            matches.append({"type": "glossary", "term": official, "aliases": aliases})

    if wanted and allowed & dictionary_labels:
        for column, entry in sorted(dictionary.items()):
            if wanted in (column.casefold(), column.split(".", 1)[1].casefold()):
                matches.append(
                    {
                        "type": "column",
                        "column": column,
                        "definition": entry.definition,
                        "unit": entry.unit,
                        "governed_by": entry.governed_by,
                    }
                )
    return {"term": term, "matches": matches}
