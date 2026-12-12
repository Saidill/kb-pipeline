"""PDF loader: one part per page."""

from pathlib import Path

from pypdf import PdfReader

from kb.loaders.base import make_document
from kb.models import Document, DocumentPart, SourceMetadata


def load_pdf(path: Path, meta: SourceMetadata) -> Document:
    """Load a PDF. Text is kept as extracted; headers/footers are removed later in cleaning."""
    reader = PdfReader(path)
    parts = [
        DocumentPart(location=f"page {number}", text=page.extract_text() or "")
        for number, page in enumerate(reader.pages, start=1)
    ]
    return make_document(meta, path, parts)
