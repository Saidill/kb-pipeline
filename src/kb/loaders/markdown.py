"""Markdown loader: one part per heading, located by its heading path."""

import re
from pathlib import Path

from kb.loaders.base import make_document
from kb.models import Document, DocumentPart, SourceMetadata

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")


def load_markdown(path: Path, meta: SourceMetadata) -> Document:
    """Split at headings. Raw Markdown (including broken HTML) is kept for the cleaning step.

    The location is the heading path, e.g. "FAQ Kartu Kredit > Berapa limit kartu kredit?",
    so a chunk can be traced to the exact question it came from.
    """
    sections: list[tuple[str, list[str]]] = [("(intro)", [])]
    stack: list[tuple[int, str]] = []  # (level, title) of the current heading path
    in_fence = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
        match = None if in_fence else HEADING.match(line)
        if match:
            level, title = len(match.group(1)), match.group(2)
            stack = [(lvl, t) for lvl, t in stack if lvl < level] + [(level, title)]
            sections.append((" > ".join(t for _, t in stack), [line]))
        else:
            sections[-1][1].append(line)

    parts = [
        DocumentPart(location=f"heading {heading!r}", text="\n".join(lines).strip())
        for heading, lines in sections
    ]
    return make_document(meta, path, parts)
