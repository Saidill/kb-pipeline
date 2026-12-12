"""Structure-aware chunking: split along the document's own structure, not fixed windows.

- PDF: by section heading (sections may span pages; the location lists the pages)
- Word / Markdown: one chunk per section part from the loader
- Excel / CSV: one chunk per row, prefixed with the table's name for context
- Chat: one chunk per thread; SQL: one chunk per table or column document
Tiny prose sections (e.g. a lone title) are merged into the next one, and very long ones are
split at line boundaries.
"""

from dataclasses import dataclass, field

from kb.clean import SENTENCE_END, file_kind
from kb.config import HEADING_MAX_CHARS, MAX_CHUNK_CHARS, MIN_CHUNK_CHARS
from kb.models import Document, SourceMetadata


@dataclass(frozen=True)
class DraftChunk:
    """A chunk before tagging: text plus where it came from."""

    source: SourceMetadata
    source_hash: str
    location: str
    text: str


@dataclass
class _Section:
    locations: list[str]
    lines: list[str] = field(default_factory=list)
    has_body: bool = True

    @property
    def text(self) -> str:
        return "\n".join(self.lines).strip()


def is_heading(line: str) -> bool:
    """Short line that does not end a sentence and is not a bullet, e.g. '3. Jenis Kartu'."""
    line = line.strip()
    return (
        0 < len(line) <= HEADING_MAX_CHARS
        and not line.startswith("- ")
        and not line.endswith(SENTENCE_END)
    )


def _span(first: str, last: str) -> str:
    return first if first == last else f"{first} to {last}"


def _pdf_sections(doc: Document) -> list[_Section]:
    sections: list[_Section] = []
    pages: list[list[str]] = []  # page labels covered by each section
    for part in doc.parts:
        for line in part.text.splitlines():
            if not line.strip():
                continue
            if is_heading(line) or not sections:
                sections.append(_Section(locations=[], lines=[line], has_body=not is_heading(line)))
                pages.append([part.location])
            else:
                sections[-1].lines.append(line)
                sections[-1].has_body = True
                if pages[-1][-1] != part.location:
                    pages[-1].append(part.location)
    for section, covered in zip(sections, pages, strict=True):
        heading = section.lines[0] if is_heading(section.lines[0]) else "(no heading)"
        section.locations = [f"{_span(covered[0], covered[-1])}, section {heading!r}"]
    return sections


def _merge_small(sections: list[_Section]) -> list[_Section]:
    """Merge heading-only or tiny sections into the following section."""
    merged: list[_Section] = []
    carry: _Section | None = None
    for index, section in enumerate(sections):
        if carry is not None:
            section = _Section(
                carry.locations + section.locations,
                carry.lines + section.lines,
                has_body=section.has_body,
            )
            carry = None
        is_last = index == len(sections) - 1
        if not is_last and (not section.has_body or len(section.text) < MIN_CHUNK_CHARS):
            carry = section
            continue
        merged.append(section)
    return merged


def _split_oversized(location: str, text: str) -> list[tuple[str, str]]:
    """Split text longer than MAX_CHUNK_CHARS at line boundaries."""
    if len(text) <= MAX_CHUNK_CHARS:
        return [(location, text)]
    pieces: list[list[str]] = [[]]
    for line in text.splitlines():
        if pieces[-1] and len("\n".join(pieces[-1] + [line])) > MAX_CHUNK_CHARS:
            pieces.append([])
        pieces[-1].append(line)
    return [(f"{location} (part {i})", "\n".join(p)) for i, p in enumerate(pieces, start=1)]


def humanize(name: str) -> str:
    """'suku_bunga_produk' -> 'Suku Bunga Produk'."""
    return name.replace("_", " ").title()


def _row_chunks(doc: Document) -> list[tuple[str, str]]:
    context = humanize(doc.source.doc_family)
    chunks = []
    for part in doc.parts:
        sheet = part.fields.get("sheet")
        prefix = f"{context} ({sheet})" if sheet else context
        chunks.append((part.location, f"{prefix}: {part.text}"))
    return chunks


def chunk_document(doc: Document) -> list[DraftChunk]:
    """Split one cleaned document into draft chunks."""
    kind = file_kind(doc)
    if kind == "pdf":
        sections = _merge_small(_pdf_sections(doc))
        pieces = [(" + ".join(s.locations), s.text) for s in sections]
    elif kind in ("docx", "md"):
        sections = _merge_small([_Section([p.location], p.text.splitlines()) for p in doc.parts])
        pieces = [(" + ".join(s.locations), s.text) for s in sections]
    elif kind in ("xlsx", "csv"):
        pieces = _row_chunks(doc)
    else:  # chat threads and SQL table/column documents are already one unit each
        pieces = [(part.location, part.text) for part in doc.parts]

    drafts = []
    for location, text in pieces:
        for piece_location, piece_text in _split_oversized(location, text):
            drafts.append(DraftChunk(doc.source, doc.source_hash, piece_location, piece_text))
    return drafts


def chunk_documents(documents: list[Document]) -> list[DraftChunk]:
    """Chunk every document, keeping document order."""
    return [draft for doc in documents for draft in chunk_document(doc)]
