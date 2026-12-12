"""Tagging: resolve glossary aliases and attach full metadata and lineage to every chunk.

`text` keeps the original wording (for display and citation). `normalized_text` is the
same text with the official terms of any aliases found appended, so a chunk that only says
"KK" is also found by a search for "Kartu Kredit" (and, at query time, the other way round).
"""

import re
from datetime import datetime
from pathlib import Path

import yaml

from kb import PIPELINE_VERSION
from kb.chunk import DraftChunk
from kb.models import Chunk, Lineage

Glossary = dict[str, list[str]]


class GlossaryError(ValueError):
    """`glossary.yaml` is invalid."""


def load_glossary(path: Path) -> Glossary:
    """Read `glossary.yaml` ({terms: {official term: [aliases]}}). One alias, one term."""
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    terms = content.get("terms") if isinstance(content, dict) else None
    if not isinstance(terms, dict):
        raise GlossaryError(f"{path}: expected a top-level 'terms' mapping")
    owner: dict[str, str] = {}
    for term, aliases in terms.items():
        for alias in aliases:
            key = alias.casefold()
            if owner.setdefault(key, term) != term:
                raise GlossaryError(f"alias {alias!r} belongs to {owner[key]!r} and {term!r}")
    return {term: list(aliases) for term, aliases in terms.items()}


def _pattern(phrase: str) -> re.Pattern[str]:
    """Match `phrase` as a whole word. Underscores count as separators, so 'lmt' matches
    'lmt_amt'. All-caps aliases (KK, CC, KTA) are case-sensitive so they do not match
    ordinary lowercase words; other phrases ignore case."""
    flags = 0 if phrase.isupper() else re.IGNORECASE
    return re.compile(rf"(?<![0-9A-Za-z]){re.escape(phrase)}(?![0-9A-Za-z])", flags)


def resolved_terms(text: str, glossary: Glossary) -> list[str]:
    """Official terms whose alias appears in `text` but which are not written out already."""
    found = []
    for term, aliases in glossary.items():
        if _pattern(term).search(text):
            continue
        if any(_pattern(alias).search(text) for alias in aliases):
            found.append(term)
    return sorted(found)


def normalize_text(text: str, glossary: Glossary) -> str:
    """Append resolved official terms; unchanged when no alias is found."""
    terms = resolved_terms(text, glossary)
    return f"{text}\n\nIstilah resmi: {'; '.join(terms)}" if terms else text


def build_chunks(
    drafts: list[DraftChunk], glossary: Glossary, *, run_id: str, ingested_at: datetime
) -> list[Chunk]:
    """Turn draft chunks into `Chunk`s. Ids are `<source_id>#<nnn>`, numbered per source in
    document order, so they are stable as long as the source does not change."""
    counters: dict[str, int] = {}
    chunks = []
    for draft in drafts:
        source_id = draft.source.source_id
        counters[source_id] = counters.get(source_id, 0) + 1
        chunk_id = f"{source_id}#{counters[source_id]:03d}"
        chunks.append(
            Chunk(
                text=draft.text,
                normalized_text=normalize_text(draft.text, glossary),
                source=draft.source,
                lineage=Lineage(
                    chunk_id=chunk_id,
                    source_id=source_id,
                    file_path=draft.source.file_path,
                    location=draft.location,
                    source_hash=draft.source_hash,
                    ingested_at=ingested_at,
                    ingestion_run_id=run_id,
                    pipeline_version=PIPELINE_VERSION,
                ),
            )
        )
    return chunks
