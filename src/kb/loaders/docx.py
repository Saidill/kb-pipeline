"""Word loader: one part per Heading 1 section."""

from pathlib import Path

import docx

from kb.loaders.base import make_document
from kb.models import Document, DocumentPart, SourceMetadata

INTRO = "(intro)"  # text before the first heading, e.g. the document title


def load_docx(path: Path, meta: SourceMetadata) -> Document:
    """Load a .docx file, splitting at each 'Heading 1' paragraph. Bullets get a '- ' prefix."""
    sections: list[tuple[str, list[str]]] = [(INTRO, [])]
    for paragraph in docx.Document(str(path)).paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = paragraph.style.name if paragraph.style is not None else ""
        if style == "Heading 1":
            sections.append((text, [text]))
        elif style.startswith("List"):
            sections[-1][1].append(f"- {text}")
        else:
            sections[-1][1].append(text)

    parts = [
        DocumentPart(location=f"section {heading!r}", text="\n".join(lines))
        for heading, lines in sections
    ]
    return make_document(meta, path, parts)
